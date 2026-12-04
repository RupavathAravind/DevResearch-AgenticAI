"""Structured outputs each agent node must produce."""

from typing import Literal

from pydantic import BaseModel, Field


class Requirements(BaseModel):
    summary: str
    functional: list[str] = []
    non_functional: list[str] = []
    acceptance_criteria: list[str]
    search_queries: list[str] = Field(
        description="2-5 short queries for finding the relevant code"
    )


class ResearchQueries(BaseModel):
    queries: list[str] = Field(description="Up to 3 web search queries")


class ResearchReport(BaseModel):
    problem: str
    possible_causes: list[str] = []
    evidence: list[str] = []
    documentation: list[str] = Field(default=[], description="URLs from the sources")
    recommended_solution: str
    confidence: Literal["low", "medium", "high"]


class PlanStep(BaseModel):
    id: int
    description: str
    files: list[str] = []


class Plan(BaseModel):
    steps: list[PlanStep]


class Edit(BaseModel):
    path: str
    search: str = Field(description="Exact text that occurs once in the file")
    replace: str


class NewFile(BaseModel):
    path: str
    content: str


class CodeChanges(BaseModel):
    explanation: str
    edits: list[Edit] = []
    new_files: list[NewFile] = []


class FailureAnalysis(BaseModel):
    root_cause: str
    recommended_change: str
    fault_in: Literal["code", "generated_test"] = "code"


class ReviewIssue(BaseModel):
    severity: Literal["low", "medium", "high"]
    file: str | None = None
    line: int | None = None
    description: str


class Review(BaseModel):
    decision: Literal["APPROVE", "REJECT"]
    score: float = Field(ge=0, le=10)
    security_risk: Literal["low", "medium", "high"]
    issues: list[ReviewIssue] = []
