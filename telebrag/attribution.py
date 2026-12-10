from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto

from telegram import (
    Message,
    MessageOriginChannel,
    MessageOriginChat,
    MessageOriginHiddenUser,
    MessageOriginUser,
    User,
)

from telebrag.db import Database


@dataclass(frozen=True)
class AttributedAuthor:
    user_id: int
    username: str | None
    display_name: str


class AuthorResolveStatus(Enum):
    OK = auto()
    HIDDEN_UNRESOLVED = auto()
    UNSUPPORTED = auto()
    MISSING = auto()


@dataclass(frozen=True)
class AuthorResolution:
    status: AuthorResolveStatus
    author: AttributedAuthor | None = None
    hint_name: str | None = None


def display_name_from_user(user: User) -> str:
    parts = [user.first_name or "", user.last_name or ""]
    name = " ".join(p for p in parts if p).strip()
    return name or (user.username or str(user.id))


def _from_user(user: User) -> AttributedAuthor:
    return AttributedAuthor(
        user_id=user.id,
        username=user.username,
        display_name=display_name_from_user(user),
    )


def resolve_hidden_name(db: Database, name: str) -> AuthorResolution:
    """Match a privacy-hidden forward display name to a known user."""
    matches = db.find_users_by_display_name(name)
    if len(matches) == 1:
        user_id, username, display_name = matches[0]
        return AuthorResolution(
            status=AuthorResolveStatus.OK,
            author=AttributedAuthor(
                user_id=user_id,
                username=username,
                display_name=display_name,
            ),
            hint_name=name,
        )
    return AuthorResolution(
        status=AuthorResolveStatus.HIDDEN_UNRESOLVED,
        hint_name=name,
    )


def resolve_forward_origin(db: Database, origin) -> AuthorResolution:
    if origin is None:
        return AuthorResolution(status=AuthorResolveStatus.MISSING)

    if isinstance(origin, MessageOriginUser):
        return AuthorResolution(
            status=AuthorResolveStatus.OK,
            author=_from_user(origin.sender_user),
        )

    if isinstance(origin, MessageOriginHiddenUser):
        return resolve_hidden_name(db, origin.sender_user_name)

    if isinstance(origin, MessageOriginChat):
        name = (origin.author_signature or origin.sender_chat.title or "").strip()
        if not name:
            return AuthorResolution(status=AuthorResolveStatus.UNSUPPORTED)
        return resolve_hidden_name(db, name)

    if isinstance(origin, MessageOriginChannel):
        name = (origin.author_signature or origin.chat.title or "").strip()
        if not name:
            return AuthorResolution(status=AuthorResolveStatus.UNSUPPORTED)
        return resolve_hidden_name(db, name)

    return AuthorResolution(status=AuthorResolveStatus.UNSUPPORTED)


def resolve_score_author(db: Database, message: Message) -> AuthorResolution:
    """Credit the original author: forward origin if present, else message.from_user."""
    if message.forward_origin is not None:
        return resolve_forward_origin(db, message.forward_origin)
    if message.from_user is None:
        return AuthorResolution(status=AuthorResolveStatus.MISSING)
    return AuthorResolution(
        status=AuthorResolveStatus.OK,
        author=_from_user(message.from_user),
    )
