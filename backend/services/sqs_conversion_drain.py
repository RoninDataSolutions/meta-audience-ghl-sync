"""
SQS drain for Stripe → EventBridge → SQS conversion events.

Stripe's EventBridge partner integration wraps each Stripe event in an
EventBridge envelope:

    {
      "version": "0",
      "id": "...",
      "detail-type": "checkout.session.completed",
      "source": "aws.partner/stripe.com/ed_*",
      "detail": { <the original Stripe event payload> }
    }

We unwrap the envelope and feed `detail.data.object` (the Checkout Session)
into the existing process_conversion pipeline — same code path the webhook
would have used.

Idempotency: process_conversion already dedupes by stripe_session_id, so
re-drains of the same message are safe.

Failure handling: messages are only deleted from SQS *after* successful
processing. Failures get reprocessed on the next drain (up to retention =
14 days). For poison messages, set up a DLQ in AWS later.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any

import boto3
from sqlalchemy.orm import Session

from services.conversion_tracker import process_conversion

logger = logging.getLogger(__name__)

# Configured at deploy time; can be overridden by env var.
SQS_QUEUE_URL = os.environ.get(
    "SQS_CONVERSION_QUEUE_URL",
    "https://sqs.us-east-1.amazonaws.com/724462380600/ghl-sync-stripe-conversions",
)

# Tunables. 10 is SQS's max per ReceiveMessage call.
BATCH_SIZE = 10
# Total messages to process per drain run. Caps work per scheduler tick so a
# huge backlog doesn't starve other jobs.
MAX_MESSAGES_PER_DRAIN = 500


def _sqs_client():
    from config import settings
    kwargs: dict = {"region_name": settings.AWS_REGION}
    if settings.AWS_ACCESS_KEY_ID:
        kwargs["aws_access_key_id"] = settings.AWS_ACCESS_KEY_ID
        kwargs["aws_secret_access_key"] = settings.AWS_SECRET_ACCESS_KEY
    return boto3.client("sqs", **kwargs)


def _unwrap_eventbridge(body: str) -> dict | None:
    """
    Pull the Stripe Checkout Session out of the EventBridge envelope.

    Returns None if the message isn't a checkout.session.completed event we
    care about (so we still delete it from the queue without processing).
    """
    try:
        envelope = json.loads(body)
    except Exception as e:
        logger.warning(f"SQS drain: message body is not JSON, skipping: {e}")
        return None

    detail_type = envelope.get("detail-type") or envelope.get("detailType") or ""
    if detail_type != "checkout.session.completed":
        logger.info(f"SQS drain: skipping detail-type={detail_type!r}")
        return None

    detail = envelope.get("detail") or {}
    # Stripe→EventBridge sends the full Stripe Event object as detail.
    # The Checkout Session lives at detail.data.object.
    stripe_session = (detail.get("data") or {}).get("object")
    if not stripe_session or not isinstance(stripe_session, dict):
        logger.warning("SQS drain: envelope missing detail.data.object")
        return None
    return stripe_session


async def drain_queue(
    db: Session,
    queue_url: str | None = None,
    max_messages: int = MAX_MESSAGES_PER_DRAIN,
    account_id: str | None = "act_89313216",
) -> dict[str, Any]:
    """
    Receive up to `max_messages` from the conversion queue, process each, and
    delete on success. Called by the scheduler every 6h (or manually).

    `account_id` is forwarded to process_conversion so it can resolve CAPI
    credentials from AWS Secrets Manager. Single-account default for now;
    multi-account would route by inspecting the Stripe event's account field.
    """
    queue_url = queue_url or SQS_QUEUE_URL
    sqs = _sqs_client()
    stats = {"received": 0, "processed": 0, "skipped": 0, "failed": 0, "deleted": 0}

    while stats["received"] < max_messages:
        resp = sqs.receive_message(
            QueueUrl=queue_url,
            MaxNumberOfMessages=BATCH_SIZE,
            WaitTimeSeconds=2,   # short long-poll — empty drain exits fast
            VisibilityTimeout=120,
        )
        messages = resp.get("Messages", [])
        if not messages:
            break

        stats["received"] += len(messages)

        for msg in messages:
            receipt = msg["ReceiptHandle"]
            session = _unwrap_eventbridge(msg.get("Body", ""))
            if session is None:
                # Not a checkout event or malformed — delete and move on.
                sqs.delete_message(QueueUrl=queue_url, ReceiptHandle=receipt)
                stats["skipped"] += 1
                stats["deleted"] += 1
                continue

            try:
                result = await process_conversion(session, db, source="sqs", account_id=account_id)
                stats["processed"] += 1
                # On success, delete from queue. Idempotency on
                # stripe_session_id keeps re-deliveries safe even without this,
                # but cleaning up keeps the queue small.
                sqs.delete_message(QueueUrl=queue_url, ReceiptHandle=receipt)
                stats["deleted"] += 1
                logger.info(f"SQS drain: processed {result.get('status')} for "
                            f"{session.get('id')}")
            except Exception as e:
                # Leave message on queue — SQS will redeliver after
                # VisibilityTimeout. Don't catch & swallow indefinitely:
                # set up a DLQ in AWS if you want a hard ceiling.
                stats["failed"] += 1
                logger.error(
                    f"SQS drain: process_conversion failed for "
                    f"{session.get('id')}: {e}",
                    exc_info=True,
                )

    logger.info(f"SQS drain complete: {stats}")
    return stats
