"""
response_models.py
──────────────────
Pydantic schemas for all API responses returned by the Site2API service.
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class ExtractedItem(BaseModel):
    """A single structured item extracted from a repeating DOM block."""

    title: Optional[str] = Field(None, description="Primary heading text (h1-h3).")
    link: Optional[str] = Field(None, description="First anchor href found in the block.")
    image: Optional[str] = Field(None, description="First image src found in the block.")
    price: Optional[str] = Field(None, description="Price string when a currency pattern is detected.")
    description: Optional[str] = Field(None, description="Body text from <p> or <div> elements.")


class CapturedApiCall(BaseModel):
    """A network API call captured during page rendering."""

    method: str = Field(..., description="HTTP method (GET, POST, etc.)")
    url: str = Field(..., description="Full URL of the API endpoint.")
    status: int = Field(..., description="HTTP response status code.")
    content_type: str = Field("", description="Response Content-Type header.")
    resource_type: str = Field("", description="Playwright resource type (xhr, fetch, etc.)")
    response_preview: str = Field("", description="First 2KB of the response body.")
    is_third_party: bool = Field(False, description="True if the call is to a third-party domain.")
    post_data: Optional[str] = Field(None, description="POST/PUT/PATCH request body (if any).")


class ExtractionResponse(BaseModel):
    """Top-level API response containing all extracted items."""

    source: str = Field(..., description="Domain of the scraped website.")
    count: int = Field(..., description="Number of items extracted.")
    items: list[ExtractedItem] = Field(default_factory=list, description="List of extracted items.")
    api_calls: list[CapturedApiCall] = Field(default_factory=list, description="API calls captured during page load.")


class ErrorResponse(BaseModel):
    """Standard error envelope returned on failure."""

    detail: str = Field(..., description="Human-readable error message.")
    status_code: int = Field(..., description="HTTP status code.")

