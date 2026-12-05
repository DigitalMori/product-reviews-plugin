"""The review request email: plain HTML built with escaping, translated into the customer's language."""

from html import escape
from typing import Any, Callable, List

from app.core.i18n import get_translator
from app.plugins.product_reviews.requests import Recipient


class RequestMailer:
    def __init__(self, deliver: Callable[[Any], None], message_factory: Callable[..., Any], base_url: str, store_name: str):
        self._deliver, self._message, self._base = deliver, message_factory, base_url.rstrip("/")
        self._store = store_name or "ZenShop"

    def links(self, product_id: int, token: str) -> "tuple[str, str]":
        return f"{self._base}/catalog/{int(product_id)}#zenshop-reviews", f"{self._base}/api/v1/plugins/product_reviews/unsubscribe/{token}"

    def build(self, recipient: Recipient, products: List[Any], token: str) -> Any:
        t = get_translator(recipient.locale) if recipient.locale else (lambda text: text)
        unsubscribe = self.links(products[0][0], token)[1]
        greeting = t("Hi {name},").replace("{name}", escape(recipient.name or ""))
        items = "".join(
            f'<li style="margin:10px 0">{escape(name)} &mdash; <a href="{escape(self.links(pid, token)[0], quote=True)}" style="color:#0f766e">{escape(t("Write a review"))}</a></li>'
            for pid, name in products
        )
        html = (
            f'<div style="font-family:Arial,sans-serif;max-width:560px;margin:auto;color:#0f172a"><h2>{escape(self._store)}</h2>'
            f'<p>{greeting}</p><p>{escape(t("How did your order go? Your review helps other customers choose."))}</p><ul>{items}</ul>'
            f'<p style="font-size:12px;color:#64748b"><a href="{escape(unsubscribe, quote=True)}" style="color:#64748b">{escape(t("Stop these requests"))}</a></p></div>'
        )
        text = "\n".join(
            [t("Hi {name},").replace("{name}", recipient.name or ""), t("How did your order go? Your review helps other customers choose.")]
            + [f"- {name}: {self.links(pid, token)[0]}" for pid, name in products]
            + [f"{t('Stop these requests')}: {unsubscribe}"]
        )
        return self._message(to=recipient.email, subject=t("How was your order?"), body_text=text, body_html=html)

    def send(self, recipient: Recipient, products: List[Any], token: str) -> None:
        self._deliver(self.build(recipient, products, token))
