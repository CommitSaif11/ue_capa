"""Strict output schema (pydantic) for the per-unit LLM band extractor.

The model's raw JSON is validated against this before it's accepted —
extra="forbid" rejects any field the model invents that isn't in the schema,
every field is typed, and the model_validator enforces the same
maxUplinkDutyCycle/pc2 rule stated in the prompt rather than just hoping the
model followed it. A response that fails validation is treated exactly like
unparseable JSON: dropped, not silently accepted.

Mirrors extract_llm_unitwise.PROMPT_TEMPLATE's schema exactly — any drift
between the two should be fixed in both places.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ModulationField(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: str = "single"
    value: str

    @field_validator("value")
    @classmethod
    def _valid_modulation(cls, v: str) -> str:
        if v not in ("qam64", "qam256"):
            raise ValueError(f"unexpected modulation value {v!r} (expected qam64/qam256)")
        return v


class BandwidthEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scs: int
    bandwidthsDl: list[int] | None = None
    bandwidthsUl: list[int] | None = None

    @field_validator("scs")
    @classmethod
    def _sane_scs(cls, v: int) -> int:
        if v not in (15, 30, 60, 120, 240):
            raise ValueError(f"unexpected scs {v!r} kHz (expected one of 15/30/60/120/240)")
        return v


class ExtrasFields(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    bandNR: int
    multipleTCI: str = ""
    pusch_256QAM: str = Field("", alias="pusch-256QAM")
    rateMatchingLTE_CRS: str = Field("", alias="rateMatchingLTE-CRS")
    modifiedMPR_Behaviour: str = Field("", alias="modifiedMPR-Behaviour")
    powerBoosting_pi2BPSK: str = Field("", alias="powerBoosting-pi2BPSK")
    asymmetricBandwidthCombinationSet: str = ""


class NrBandExtraction(BaseModel):
    """Strict schema for one LLM-extracted NR band."""
    model_config = ConfigDict(extra="forbid")

    band: int = Field(ge=1, le=1000)
    modulationDl: ModulationField
    modulationUl: ModulationField
    powerClass: str
    bandwidths: list[BandwidthEntry] = Field(default_factory=list)
    rateMatchingLteCrs: bool | None = None
    maxUplinkDutyCycle: int | None = Field(default=None, ge=0, le=100)
    extras: ExtrasFields

    @field_validator("powerClass")
    @classmethod
    def _valid_power_class(cls, v: str) -> str:
        if not re.fullmatch(r"pc[0-9]", v):
            raise ValueError(f"unexpected powerClass {v!r} (expected pc<digit>)")
        return v

    @model_validator(mode="after")
    def _duty_cycle_requires_pc2(self) -> "NrBandExtraction":
        if self.maxUplinkDutyCycle is not None and self.powerClass != "pc2":
            raise ValueError(
                f"maxUplinkDutyCycle={self.maxUplinkDutyCycle} present but "
                f"powerClass={self.powerClass!r} (rule: only valid for pc2)"
            )
        return self
