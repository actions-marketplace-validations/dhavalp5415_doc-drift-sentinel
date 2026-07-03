"""Pydantic models shared across extraction and verification passes."""

from typing import List, Literal, Optional

from pydantic import BaseModel


ClaimCategory = Literal[
    "cli_flag",
    "cli_command",
    "env_var",
    "file_path",
    "api_signature",
    "config_key",
    "install_command",
    "code_example",
    "dependency",
    "other",
]


class Claim(BaseModel):
    category: ClaimCategory
    claim: str
    quote: str
    source_file: str
    search_terms: List[str]


class ClaimList(BaseModel):
    claims: List[Claim]


VerdictStatus = Literal["ok", "drifted", "unverifiable"]


class Verdict(BaseModel):
    claim_index: int
    status: VerdictStatus
    evidence: str
    suggested_fix: Optional[str] = None


class VerdictList(BaseModel):
    verdicts: List[Verdict]


class FixPatch(BaseModel):
    file: str
    old_text: str
    new_text: str
    rationale: str
    claim_index: int


class FixPatchList(BaseModel):
    patches: List[FixPatch]


FixStatus = Literal["applied", "rejected", "reverted"]


class FixResult(BaseModel):
    patch: FixPatch
    status: FixStatus
    reason: Optional[str] = None
    self_check: Optional[str] = None
