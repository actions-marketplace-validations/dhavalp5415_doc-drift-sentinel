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
