# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
from typing import Any, Optional

from openviking_cli.utils.logger import get_logger

from .embedding_msg import EmbeddingMsg
from .named_queue import NamedQueue

logger = get_logger(__name__)


class EmbeddingQueue(NamedQueue):
    """EmbeddingQueue: Named queue specifically for processing EmbeddingMsg.

    Supports direct enqueue and dequeue of EmbeddingMsg objects.
    """

    @staticmethod
    def _parse_message(data_dict: Any) -> Optional[EmbeddingMsg]:
        """Parse an EmbeddingMsg from envelope dict, JSON string, or bare dict."""
        if isinstance(data_dict, EmbeddingMsg):
            return data_dict
        if isinstance(data_dict, str):
            try:
                return EmbeddingMsg.from_json(data_dict)
            except Exception as e:
                logger.debug(f"[EmbeddingQueue] Failed to parse message JSON: {e}")
                return None
        if not isinstance(data_dict, dict):
            return None

        if "data" in data_dict:
            inner = data_dict["data"]
            if isinstance(inner, str):
                try:
                    return EmbeddingMsg.from_json(inner)
                except Exception as e:
                    logger.debug(f"[EmbeddingQueue] Failed to parse message data: {e}")
                    return None
            if isinstance(inner, dict):
                try:
                    return EmbeddingMsg.from_dict(inner)
                except Exception as e:
                    logger.debug(
                        f"[EmbeddingQueue] Failed to create EmbeddingMsg from data dict: {e}"
                    )
                    return None

        try:
            return EmbeddingMsg.from_dict(data_dict)
        except Exception as e:
            logger.debug(f"[EmbeddingQueue] Failed to create EmbeddingMsg from dict: {e}")
            return None

    def _deserialize_dlq_payload(self, payload: Any) -> EmbeddingMsg:
        """Rehydrate raw DLQ payload into EmbeddingMsg before re-enqueuing."""
        msg = self._parse_message(payload)
        if msg is None:
            raise ValueError(f"Unable to deserialize EmbeddingMsg from DLQ payload: {type(payload).__name__}")
        return msg

    async def enqueue(self, msg: Optional[EmbeddingMsg]) -> str:
        """Serialize EmbeddingMsg object and store in queue."""
        if msg is None:
            logger.warning("Embedding message is None, skipping enqueuing")
            return ""
        logger.debug("Enqueued embedding message: uri=%s", msg.context_data.get("uri", ""))
        return await super().enqueue(msg.to_dict())

    async def dequeue(self) -> Optional[EmbeddingMsg]:
        """Get message from queue and deserialize to EmbeddingMsg object."""
        data_dict = await super().dequeue()
        if not data_dict:
            return None
        return self._parse_message(data_dict)

    async def peek(self) -> Optional[EmbeddingMsg]:
        """Peek at head message in queue."""
        data_dict = await super().peek()
        if not data_dict:
            return None
        return self._parse_message(data_dict)
