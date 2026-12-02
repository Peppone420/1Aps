"""Create local, unpublished digital-product drafts from market research leads."""
import csv
import re
from pathlib import Path


def create_product_draft(opportunity, output_dir="products/drafts"):
    """Build a small, editable customer-discovery toolkit and Payhip listing draft."""
    niche = str(opportunity.get("niche") or "General")
    slug = re.sub(r"[^a-z0-9]+", "-", niche.lower()).strip("-") or "general"
    folder = Path(output_dir) / f"customer-validation-kit-{slug}"
    folder.mkdir(parents=True, exist_ok=True)
    title = f"{niche} Customer Validation Kit"
    source_title = str(opportunity.get("title") or "Market research signal")
    source_url = str(opportunity.get("url") or "")
    score = int(opportunity.get("monetization_score") or 0)
    signal = str(opportunity.get("monetization_signal") or "Demand signal to validate")

    readme = f"""# {title}

**Status:** draft for human review — not published, not yet validated commercially.

## Why this draft exists
The Market agent found a possible monetization signal in the **{niche}** niche.
This is a research lead, not proof of willingness to pay.

- Source headline: {source_title}
- Source: {source_url}
- Internal signal score: {score}/100 (heuristic, not a probability)
- Extracted signal: {signal}

## Included files
- `validation_tracker.csv`: editable tracker for customer interviews and willingness-to-pay evidence.
- `payhip_listing.md`: ready-to-edit product page copy and a cautious suggested price.
- `research_brief.md`: validation plan before spending time on a full product.

## Before selling
1. Interview at least 5 people in the target segment.
2. Collect 3 independent examples of the problem and current workaround.
3. Test the offer with a waitlist or manual pre-sale; do not claim demand from this one signal.
4. Check legal, tax, privacy and platform requirements.
5. Review and approve the files and listing manually.
"""
    brief = f"""# Validation brief — {niche}

## Hypothesis
People in this niche may pay for a practical toolkit that helps them document a recurring workflow, compare options and make a decision faster.

## Evidence available
- Headline: {source_title}
- URL: {source_url}
- Signal: {signal}
- Heuristic score: {score}/100

## Validation steps
- Identify a narrow buyer role and one costly/repeated task.
- Conduct 5–10 short interviews; ask about past behaviour, not hypothetical interest.
- Record existing tools, workaround, frequency, cost and urgency.
- Build only the smallest useful template/checklist after repeated evidence.
- Test a €9–€19 one-time offer with a clear refund policy.
- Proceed only if people outside the research sample show genuine willingness to pay.

## Decision rule
Do not label the idea validated until at least 3 independent target customers confirm the same problem and at least 1 makes a real purchase or paid pilot commitment.
"""
    listing = f"""# Payhip listing draft — {title}

**Suggested test price:** €9.90 (hypothesis only; adjust after validation)

## Short description
A practical, editable customer-validation pack for professionals working in {niche.lower()}. Organise discovery conversations, document real pain points and decide what is worth building.

## What the buyer receives
- Customer interview and problem-validation tracker (CSV)
- Step-by-step validation brief (Markdown)
- Simple evidence-based go/no-go checklist

## Full description
Stop building from guesses. Use this lightweight toolkit to capture customer conversations, compare current workarounds and test whether a problem is urgent enough to pay for. Designed as a starting point: adapt the questions and workflow to your own business.

## Important
This is a draft listing. Do not publish until the content is reviewed, the files are tested with real users, and the product's claims and price are validated.
"""
    (folder / "README.md").write_text(readme, encoding="utf-8")
    (folder / "research_brief.md").write_text(brief, encoding="utf-8")
    (folder / "payhip_listing.md").write_text(listing, encoding="utf-8")
    with (folder / "validation_tracker.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["date", "customer_segment", "role", "problem_in_their_words",
                         "frequency", "current_workaround", "cost_of_problem",
                         "willingness_to_pay_evidence", "follow_up", "status"])
    return {"slug": folder.name, "path": str(folder), "title": title, "status": "draft_unpublished"}
