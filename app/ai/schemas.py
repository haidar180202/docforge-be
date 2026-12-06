"""Pydantic contracts for AI output."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.errors import AiInvalidOutputError

Number = int | float


class ProposedMapping(BaseModel):
    """One mapping instruction: raw-data field -> template target."""

    model_config = ConfigDict(extra="ignore")

    target: str
    source: str
    transform: str | None = None
    note: str | None = None


class ClarificationQuestion(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    question: str
    kind: Literal["choice", "text", "number", "date_format", "currency_format"] = "text"
    options: list[str] | None = None
    default: str | None = None


class AnalysisResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    proposed_mapping: list[ProposedMapping] = Field(default_factory=list)
    clarification_questions: list[ClarificationQuestion] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)

    @field_validator("assumptions", mode="before")
    @classmethod
    def _coerce_assumptions(cls, value):
        if value is None:
            return []
        if isinstance(value, str):
            return [value]
        return value


class Section(BaseModel):
    model_config = ConfigDict(extra="ignore")

    heading: str | None = None
    paragraphs: list[str] = Field(default_factory=list)
    bullets: list[str] = Field(default_factory=list)
    table_ref: str | None = None


class Table(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = "Table"
    columns: list[str] = Field(default_factory=list)
    rows: list[list[str | Number | None]] = Field(default_factory=list)

    @field_validator("rows", mode="before")
    @classmethod
    def _pad_rows(cls, value):
        if value is None:
            return []
        return value


class KeyValue(BaseModel):
    model_config = ConfigDict(extra="ignore")

    label: str
    value: str | Number | None = None
    target_ref: str | None = None


class FinalPayload(BaseModel):
    """Format-agnostic document body consumed by every renderer."""

    model_config = ConfigDict(extra="ignore")

    document_title: str | None = None
    sections: list[Section] = Field(default_factory=list)
    tables: list[Table] = Field(default_factory=list)
    key_values: list[KeyValue] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _require_content(self) -> FinalPayload:
        if not (self.sections or self.tables or self.key_values or self.document_title):
            raise ValueError(
                "FinalPayload must contain at least one of title/sections/tables/key_values"
            )
        return self

    # -- required-field enforcement (drives the repair loop) ----------------
    def searchable_tokens(self) -> set[str]:
        tokens: set[str] = set()
        if self.document_title:
            tokens.add(self.document_title.lower())
        for section in self.sections:
            if section.heading:
                tokens.add(section.heading.lower())
            for text in [*section.paragraphs, *section.bullets]:
                tokens.add(text.lower())
        for table in self.tables:
            tokens.add(table.name.lower())
            tokens.update(column.lower() for column in table.columns)
        for item in self.key_values:
            tokens.add(item.label.lower())
        return tokens

    def full_text(self) -> str:
        chunks: list[str] = []
        if self.document_title:
            chunks.append(self.document_title)
        for section in self.sections:
            chunks.extend(filter(None, [section.heading, *section.paragraphs, *section.bullets]))
        for table in self.tables:
            chunks.append(table.name)
            chunks.extend(table.columns)
            for row in table.rows:
                chunks.extend(str(cell) for cell in row if cell is not None)
        for item in self.key_values:
            chunks.append(item.label)
            if item.value is not None:
                chunks.append(str(item.value))
        chunks.extend(self.notes)
        return "\n".join(chunks).lower()

    def validate_against(self, template_schema: dict | None) -> FinalPayload:
        """Raise ``AiInvalidOutputError`` when required template fields are missing."""
        required = required_fields(template_schema or {})
        if not required:
            return self
        tokens = self.searchable_tokens()
        text = self.full_text()
        missing = [
            field for field in required if field.lower() not in tokens and field.lower() not in text
        ]
        if missing:
            raise AiInvalidOutputError(
                "AI output missing required template fields: " + ", ".join(missing)
            )
        return self


class AiCallMeta(BaseModel):
    model: str
    duration_ms: int
    attempts: int


def required_fields(template_schema: dict) -> list[str]:
    """Best-effort extraction of mandatory field names from a parsed template schema."""
    if not isinstance(template_schema, dict):
        return []
    explicit = template_schema.get("required_fields") or template_schema.get("required") or []
    if isinstance(explicit, dict):
        explicit = list(explicit.keys())
    if isinstance(explicit, str):
        explicit = [explicit]
    fields = [str(item) for item in explicit if str(item).strip()]

    fmt = template_schema.get("format")
    if fmt == "xlsx":
        for sheet in template_schema.get("sheets", []) or []:
            for header in sheet.get("headers") or []:
                if header and str(header).strip() and str(header) not in fields:
                    fields.append(str(header).strip())
    return fields


NonEmptyStr = Annotated[str, Field(min_length=1)]
