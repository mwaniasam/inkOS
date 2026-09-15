"""
Data models for the print shop.

Everything that moves through the system is one of these three things:
  PageInfo  - what one page of a document actually is
  DocInfo   - the analysed result of one uploaded file
  Quote     - what the customer is told, plus what it truly costs you
"""

from dataclasses import dataclass, field, asdict
from datetime import datetime
from enum import Enum
from typing import Optional
import json


class PageType(str, Enum):
    """A page is either black text or it has meaningful colour on it."""
    MONO = "mono"
    COLOUR = "colour"


class OrderStatus(str, Enum):
    QUOTED = "quoted"        # price sent, customer has not confirmed
    CONFIRMED = "confirmed"  # customer said yes
    PRINTING = "printing"
    READY = "ready"
    OUT_FOR_DELIVERY = "out_for_delivery"
    DELIVERED = "delivered"
    PAID = "paid"
    CANCELLED = "cancelled"


@dataclass
class PageInfo:
    """One page of a document."""
    index: int               # 1-based, matches what the student sees
    page_type: PageType
    colour_ratio: float      # 0.0 to 1.0, fraction of pixels that are non-grey
    has_images: bool = False

    @property
    def is_colour(self) -> bool:
        return self.page_type == PageType.COLOUR


@dataclass
class DocInfo:
    """Result of analysing one uploaded file."""
    filename: str
    total_pages: int
    pages: list[PageInfo] = field(default_factory=list)
    error: Optional[str] = None

    @property
    def mono_pages(self) -> int:
        return sum(1 for p in self.pages if not p.is_colour)

    @property
    def colour_pages(self) -> int:
        return sum(1 for p in self.pages if p.is_colour)

    @property
    def colour_page_numbers(self) -> list[int]:
        """Which specific pages are colour. Students always ask this."""
        return [p.index for p in self.pages if p.is_colour]

    @property
    def ok(self) -> bool:
        return self.error is None and self.total_pages > 0


@dataclass
class LineItem:
    """One charged line on a quote."""
    label: str
    quantity: float
    unit_price: float
    subtotal: float
    cost: float = 0.0        # your true cost, never shown to the customer

    @property
    def margin(self) -> float:
        return self.subtotal - self.cost


@dataclass
class Quote:
    """A complete priced job."""
    doc: Optional[DocInfo]
    items: list[LineItem] = field(default_factory=list)
    total: float = 0.0
    cost: float = 0.0
    turnaround_minutes: int = 0
    duplex_saving: float = 0.0     # what they save by choosing duplex
    mono_saving: float = 0.0       # what they save printing colour pages in black
    notes: list[str] = field(default_factory=list)

    @property
    def margin(self) -> float:
        return self.total - self.cost

    @property
    def margin_pct(self) -> float:
        return (self.margin / self.total * 100) if self.total else 0.0


@dataclass
class Order:
    """A job in the pipeline."""
    id: Optional[int] = None
    customer_phone: str = ""
    customer_name: str = ""
    course: str = ""
    rep_referral: str = ""
    filename: str = ""
    pages: int = 0
    description: str = ""
    revenue: float = 0.0
    cost: float = 0.0
    status: OrderStatus = OrderStatus.QUOTED
    payment_method: str = ""
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    ready_at: Optional[str] = None
    delivered_at: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None

    @property
    def net(self) -> float:
        return self.revenue - self.cost

    def to_dict(self) -> dict:
        d = asdict(self)
        d["status"] = self.status.value
        return d

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)
