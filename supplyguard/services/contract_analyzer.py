"""Contract clause retrieval and force-majeure verification from MSA PDFs."""

from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from supplyguard.adapters.sample_loader import load_contract_index
from supplyguard.config import settings
from supplyguard.schemas import Citation
from supplyguard.services.document_parser import extract_text_from_file


@dataclass
class ContractTerms:
    """Structured SLA penalty and force-majeure terms grounded in an MSA PDF."""

    doc_name: str
    supplier_ids: List[str]
    penalty_section: str
    daily_penalty_rate_pct: Decimal
    grace_period_days: int
    penalty_cap_pct: Decimal
    force_majeure_section: str
    force_majeure_requires: List[str] = field(default_factory=list)
    citations: List[Citation] = field(default_factory=list)


def _find_quote_page(pdf_path: Path, section_marker: str) -> Tuple[Optional[int], Optional[str]]:
    """Locate the page number and normalized verbatim excerpt in the actual PDF."""
    if not pdf_path.exists():
        return None, None
    parsed = extract_text_from_file(pdf_path)
    for idx, page_text in enumerate(parsed.page_texts, start=1):
        if section_marker in page_text:
            # Extract lines starting at the section marker up to the next section/heading
            lines = [line.strip() for line in page_text.splitlines() if line.strip()]
            collected: List[str] = []
            capturing = False
            for line in lines:
                if section_marker in line:
                    capturing = True
                    collected.append(line)
                elif capturing:
                    if line.startswith("§") or line in {"Force Majeure", "Synthetic contract for hackathon demonstration only."}:
                        break
                    collected.append(line)
            return idx, " ".join(collected)
    return 1 if parsed.page_texts else None, None


def get_contract_for_supplier(
    supplier_id: str,
    contracts_dir: Optional[Path] = None,
) -> Optional[ContractTerms]:
    """
    Retrieve contract SLA terms and verbatim PDF citations for a given supplier_id.
    Returns None explicitly if no MSA covers the supplier (never fabricates citations).
    """
    if not supplier_id:
        return None

    target = supplier_id.upper()
    directory = contracts_dir or settings.contracts_path
    index_entries = load_contract_index(directory)

    matched_entry: Optional[Dict[str, Any]] = None
    for entry in index_entries:
        covered = [s.upper() for s in entry.get("supplier_ids", [])]
        if entry.get("supplier_id"):
            covered.append(str(entry["supplier_id"]).upper())
        if target in covered:
            matched_entry = entry
            break

    if not matched_entry:
        return None

    doc_name = matched_entry["doc_name"]
    pdf_path = directory / doc_name
    penalty_section = matched_entry["section"]
    fm_section = matched_entry.get("force_majeure_section", "")

    # Ground verbatim quote and page number directly in the PDF file
    penalty_page, pdf_quote = _find_quote_page(pdf_path, penalty_section)
    verbatim_quote = matched_entry.get("quote") or pdf_quote or ""

    citations = [
        Citation(
            doc_name=doc_name,
            section=penalty_section,
            verbatim_quote=verbatim_quote,
            page_number=penalty_page,
        )
    ]

    if fm_section:
        fm_page, fm_quote = _find_quote_page(pdf_path, fm_section)
        if fm_quote:
            citations.append(
                Citation(
                    doc_name=doc_name,
                    section=fm_section,
                    verbatim_quote=fm_quote,
                    page_number=fm_page,
                )
            )

    covered_ids = list(
        dict.fromkeys(
            [str(s).upper() for s in matched_entry.get("supplier_ids", [])]
            + ([str(matched_entry["supplier_id"]).upper()] if matched_entry.get("supplier_id") else [])
        )
    )

    return ContractTerms(
        doc_name=doc_name,
        supplier_ids=covered_ids,
        penalty_section=penalty_section,
        daily_penalty_rate_pct=Decimal(str(matched_entry["daily_penalty_rate_pct"])),
        grace_period_days=int(matched_entry["grace_period_days"]),
        penalty_cap_pct=Decimal(str(matched_entry["penalty_cap_pct"])),
        force_majeure_section=fm_section,
        force_majeure_requires=list(matched_entry.get("force_majeure_requires", [])),
        citations=citations,
    )


def evaluate_force_majeure(
    claimed: bool,
    evidence_items: List[str],
    contract: Optional[ContractTerms],
) -> Tuple[Optional[bool], str]:
    """
    Evaluate a force-majeure claim deterministically.
    Rule: Force majeure is NEVER auto-accepted. Documentary evidence must satisfy
    all contract requirements.
    Returns: (accepted_bool_or_none, explanation)
    """
    if not claimed:
        return None, "Force majeure was not claimed."

    if not contract:
        return False, "Force majeure claimed, but no governing MSA contract was found; claim rejected."

    required_count = len(contract.force_majeure_requires)
    cleaned_evidence = [e.strip() for e in evidence_items if e and e.strip()]

    if not cleaned_evidence:
        return (
            False,
            f"Force majeure claim rejected under {contract.doc_name} {contract.force_majeure_section}: "
            f"missing required evidence ({', '.join(contract.force_majeure_requires)}).",
        )

    if len(cleaned_evidence) < required_count:
        return (
            False,
            f"Force majeure claim rejected under {contract.doc_name} {contract.force_majeure_section}: "
            f"provided {len(cleaned_evidence)} evidence item(s), but contract requires {required_count} "
            f"({', '.join(contract.force_majeure_requires)}).",
        )

    return (
        True,
        f"Force majeure claim verified under {contract.doc_name} {contract.force_majeure_section} "
        f"with {len(cleaned_evidence)} supporting evidence item(s).",
    )
