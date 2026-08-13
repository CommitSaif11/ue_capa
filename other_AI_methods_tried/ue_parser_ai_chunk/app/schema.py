from __future__ import annotations
from pydantic import BaseModel, Field
from typing import Any, Optional

class EvidenceItem(BaseModel):
    anchor: Optional[str] = None
    start_line: Optional[int] = None
    end_line: Optional[int] = None

class CACombo(BaseModel):
    bands: list[int] = Field(default_factory=list)
    supportedBandwidthCombinationSet: Optional[str] = None
    caParameters: dict[str, Any] = Field(default_factory=dict)
    raw: Optional[str] = None

class ExtractResult(BaseModel):
    nr_bands: list[int] = Field(default_factory=list)
    lte_bands: list[int] = Field(default_factory=list)
    featureSetCombinations: list[int] = Field(default_factory=list)
    ca_combos: list[CACombo] = Field(default_factory=list)
    evidence: list[EvidenceItem] = Field(default_factory=list)