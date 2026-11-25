# schemas.py
from pydantic import BaseModel, ConfigDict, Field, model_validator
from typing import Self


class QuestionOptionCreate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True
    )

    content: str = Field(min_length=1, max_length=2000)
    is_correct: bool = False


class QuestionContent(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    statement: str = Field(min_length=1, max_length=5000)
    explanation: str | None = Field(default=None, max_length=10000)
    options: list[QuestionOptionCreate] = Field(
        min_length=3,
        max_length=5,
    )

    @model_validator(mode="after")
    def require_one_correct_option(self) -> Self:
        correct_count = sum(
            option.is_correct
            for option in self.options
        )

        if correct_count != 1:
            raise ValueError(
                "La pregunta debe tener exactamente una opción correcta."
            )

        return self


class GeneratedQuestion(QuestionContent):
    explanation: str = Field(min_length=1, max_length=10000)
    source_ids: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def require_valid_source_ids(self) -> Self:
        if any(
            not source_id.startswith("S")
            or not source_id[1:].isascii()
            or not source_id[1:].isdigit()
            or int(source_id[1:]) < 1
            for source_id in self.source_ids
        ):
            raise ValueError(
                "Source identifiers must use the format S1, S2, etc."
            )

        if len(self.source_ids) != len(set(self.source_ids)):
            raise ValueError("Source identifiers must be unique.")

        return self


class OptionDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str
    is_correct: bool


class QuestionDraft(BaseModel):
    """What the generator returns, before validation. It has no content rules
    on purpose: each draft is validated on its own (as a GeneratedQuestion),
    so one bad candidate does not discard the whole batch."""

    model_config = ConfigDict(extra="forbid")

    statement: str
    explanation: str
    options: list[OptionDraft]
    source_ids: list[str]


class QuestionBatchResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    questions: list[QuestionDraft] = Field(max_length=5)
    reason: str | None

    @model_validator(mode="after")
    def require_reason_for_empty_batch(self) -> Self:
        if not self.questions:
            if self.reason is None or not self.reason.strip():
                raise ValueError(
                    "A reason is required when no questions are generated."
                )

        return self


class QuestionReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_number: int = Field(ge=1)

    correct_option_number: int | None = Field(
        ge=1,
        le=5,
    )

    evidence_source_id: str | None
    evidence_quote: str | None

    accepted: bool
    issues: list[str]

    # Option numbers of the wrong options, from most to least plausible.
    distractor_order: list[int]
    # Overall quality, used to pick the best candidate.
    score: int = Field(ge=1, le=5)

    @model_validator(mode="after")
    def require_consistent_verdict(self) -> Self:
        if self.accepted:
            if self.issues:
                raise ValueError(
                    "Accepted questions cannot contain issues."
                )

            if (
                self.correct_option_number is None
                or not self.evidence_source_id
                or not self.evidence_quote
                or not self.evidence_quote.strip()
            ):
                raise ValueError(
                    "Accepted questions require an answer and evidence."
                )

            if not self.distractor_order:
                raise ValueError(
                    "Accepted questions require a distractor ranking."
                )

        elif not self.issues:
            raise ValueError(
                "Rejected questions must include an issue."
            )

        return self


class QuestionBatchReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviews: list[QuestionReview]
