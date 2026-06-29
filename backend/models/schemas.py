from pydantic import BaseModel
from typing import Optional

class TrialInput(BaseModel):
    drug_name: str
    target_condition: str
    drug_class: str  # e.g. "small_molecule", "biologic", "gene_therapy"
    prior_safety_data: str  # e.g. "strong", "moderate", "limited"
    budget_millions: float
    sponsor_type: str  # e.g. "big_pharma", "biotech", "academic"
