"""Create local, unpublished product-research drafts from market leads."""
import csv
import json
import re
from pathlib import Path

PRODUCT_PROFILES = {
    "hospitality_operations": {
        "keywords": ("airbnb", "vacation rental", "short term rental", "guest", "host", "property manager", "check-in", "check out", "b&b", "hotel"),
        "buyer_segment": "Gestori di B&B, case vacanza e property manager",
        "product_type": "Kit operativo per ospitalita: guida ospiti, checklist e inventario",
        "hypothesis": "Ridurre il tempo speso a preparare gli alloggi e gestire le informazioni ricorrenti degli ospiti.",
    },
    "ecommerce_operations": {
        "keywords": ("shopify", "ecommerce", "e-commerce", "inventory", "stock", "sku", "product catalog", "product description", "order management"),
        "buyer_segment": "Piccoli negozi online e venditori indipendenti",
        "product_type": "Kit operativo e-commerce: inventario, catalogo e margini",
        "hypothesis": "Ridurre errori e lavoro manuale nella gestione di prodotti, scorte e margini.",
    },
    "small_business_operations": {
        "keywords": ("small business", "invoice", "spreadsheet", "cash flow", "booking", "appointment", "client follow-up", "crm", "quotation", "quote"),
        "buyer_segment": "Piccole imprese e professionisti indipendenti",
        "product_type": "Modello operativo per piccole imprese: foglio di calcolo e checklist",
        "hypothesis": "Semplificare un'attivita amministrativa o organizzativa ripetitiva con uno strumento modificabile.",
    },
    "creator_assets": {
        "keywords": ("canva", "creator", "newsletter", "digital product", "template", "planner", "content calendar"),
        "buyer_segment": "Creator e micro-attivita che producono contenuti",
        "product_type": "Bundle di template e risorse digitali modificabili",
        "hypothesis": "Far risparmiare tempo nella creazione e nell'organizzazione di contenuti ricorrenti.",
    },
}


def infer_product_profile(opportunity):
    """Turn a market signal into a buyer/product hypothesis, not a demand claim."""
    text = " ".join(str(opportunity.get(key) or "") for key in
                    ("title", "niche", "monetization_signal", "description")).lower()
    ranked = []
    for key, profile in PRODUCT_PROFILES.items():
        matches = [word for word in profile["keywords"] if word in text]
        if matches:
            ranked.append((len(matches), key, profile, matches))
    if not ranked:
        return {
            "product_profile": "general_validation",
            "buyer_segment": "Da identificare con interviste",
            "product_type": "Toolkit di validazione cliente (ricerca, non prodotto finale)",
            "product_hypothesis": "Il segnale non identifica ancora un compratore o un formato specifico; serve ricerca qualitativa.",
            "hypothesis": "Il segnale non identifica ancora un compratore o un formato specifico; serve ricerca qualitativa.",
            "product_fit_score": 0,
            "product_validation_status": "insufficient_product_specificity",
            "matched_terms": [],
        }
    count, key, profile, matches = sorted(ranked, key=lambda row: (-row[0], row[1]))[0]
    evidence = str(opportunity.get("evidence_level") or "exploration_signal")
    evidence_bonus = {"revenue_signal": 20, "demand_signal": 15, "exploration_signal": 5}.get(evidence, 0)
    format_terms = ("template", "spreadsheet", "checklist", "guide", "planner", "tool", "dashboard", "kit")
    problem_terms = ("manual", "repetitive", "workflow", "problem", "struggle", "need", "time-consuming")
    score = min(100, 25 + min(count, 3) * 10
                + (15 if any(term in text for term in format_terms) else 0)
                + (10 if any(term in text for term in problem_terms) else 0)
                + evidence_bonus)
    return {
        "product_profile": key, "buyer_segment": profile["buyer_segment"],
        "product_type": profile["product_type"], "product_hypothesis": profile["hypothesis"],
        "hypothesis": profile["hypothesis"], "product_fit_score": score, "product_validation_status": "hypothesis_unvalidated",
        "matched_terms": matches,
    }


def create_product_draft(opportunity, output_dir="products/drafts"):
    """Build an evidence-first product validation pack; never auto-publish."""
    profile = infer_product_profile(opportunity)
    niche = str(opportunity.get("niche") or "General")
    source_title = str(opportunity.get("title") or "Market research signal")
    source_url = str(opportunity.get("url") or "")
    score = int(opportunity.get("monetization_score") or 0)
    signal = str(opportunity.get("monetization_signal") or "Demand signal to validate")
    title = profile["product_type"]
    external_id = str(opportunity.get("external_id") or source_title)
    slug_source = profile["product_profile"] + "-" + external_id
    slug = re.sub(r"[^a-z0-9]+", "-", slug_source.lower()).strip("-")[:64] or "general-validation"
    folder = Path(output_dir) / f"validation-{slug}"
    folder.mkdir(parents=True, exist_ok=True)
    metadata = {
        **profile, "title": title, "niche": niche, "source_title": source_title,
        "source_url": source_url, "market_signal_score": score,
        "evidence_level": str(opportunity.get("evidence_level") or "unknown"),
        "status": "draft_unpublished", "price_hypothesis_eur": None,
        "price_note": "Prezzo non assegnato: prima confrontare concorrenti e disponibilita a pagare.",
    }
    (folder / "metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    readme = f"""# {title}

**Stato:** bozza di ricerca, non pubblicata e non validata commercialmente.

- Compratore ipotizzato: {profile['buyer_segment']}
- Problema/soluzione ipotizzati: {profile['product_hypothesis']}
- Fonte: {source_title}
- URL: {source_url}
- Segnale di monetizzazione: {signal}
- Punteggio segnale: {score}/100 (euristico, non probabilita)
- Product-fit: {profile['product_fit_score']}/100 (euristico)
- Stato validazione: {profile['product_validation_status']}

Un post, una ricerca o una dichiarazione di ricavi non dimostrano che questo prodotto vendera.

## File inclusi
- research_brief.md: ipotesi e piano di validazione.
- validation_tracker.csv: registro di interviste e prove di disponibilita a pagare.
- payhip_listing.md: bozza di posizionamento, non pronta per la pubblicazione.
- metadata.json: profilo, buyer ipotizzato e stato di validazione.

## Gate prima della produzione
1. Intervistare almeno 5 persone del segmento ipotizzato.
2. Raccogliere 3 esempi indipendenti dello stesso problema e del workaround attuale.
3. Confrontare almeno 10 offerte concorrenti, prezzi e contenuti.
4. Verificare disponibilita a pagare con un acquisto o pilot pagato reale.
5. Testare i file e verificare licenze, privacy, imposte e regole della piattaforma.
"""
    brief = f"""# Product validation brief — {title}

## Compratore ipotizzato
{profile['buyer_segment']}

## Ipotesi
{profile['hypothesis']}

## Evidenza disponibile (non prova di domanda)
- Fonte: {source_title}
- URL: {source_url}
- Segnale: {signal}
- Punteggio di mercato: {score}/100 (euristico)
- Product-fit: {profile['product_fit_score']}/100 (euristico)
- Stato: {profile['product_validation_status']}

## Ricerca
- [ ] Individuare 5–10 persone che corrispondono al compratore.
- [ ] Chiedere di un episodio recente, frequenza, workaround e costo del problema.
- [ ] Registrare 3 esempi indipendenti dello stesso problema.
- [ ] Analizzare 10 offerte concorrenti: prezzo, recensioni, contenuto, lingua e differenziazione.
- [ ] Definire il prototipo minimo e misurare il tempo reale di produzione.
- [ ] Testare un pilot pagato prima di stimare vendite.

## Regola decisionale
L'idea resta un'ipotesi finche almeno 3 compratori indipendenti confermano lo stesso problema e almeno 1 effettua un acquisto o un pilot pagato.
"""
    listing = f"""# Listing hypothesis — {title}

**Prezzo:** da definire dopo analisi concorrenti e disponibilita a pagare.

## Compratore
{profile['buyer_segment']}

## Risultato ipotizzato
{profile['hypothesis']}

## Stato
Bozza di ricerca. Non pubblicare e non dichiarare risultati o funzionalita non ancora verificati.
"""
    (folder / "README.md").write_text(readme, encoding="utf-8")
    (folder / "research_brief.md").write_text(brief, encoding="utf-8")
    (folder / "payhip_listing.md").write_text(listing, encoding="utf-8")
    with (folder / "validation_tracker.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["date", "customer_segment", "role", "problem_in_their_words",
                         "frequency", "current_workaround", "cost_of_problem",
                         "willingness_to_pay_evidence", "competitor_reference", "follow_up", "status"])
    return {"slug": folder.name, "path": str(folder), "title": title,
            "status": "draft_unpublished", **profile}
