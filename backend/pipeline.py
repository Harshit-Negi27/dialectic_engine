import asyncio
import json
from datetime import date

from backend.agents import (
    agent_extract_claims,
    agent_judge_card,
    agent_perspective_v6,
    agent_rag_and_counterpoint,
    agent_rag_and_counterpoint_v3,
    agent_summarize,
    apply_relevance_filter,
    extract_source_publish_date,
    filter_and_dedupe_tavily_results,
    normalize_url,
)
from backend.config import (
    COUNTERPOINT_MODEL,
    JUDGE_MODE,
    JUDGE_MODEL,
    PROMPT_VERSION,
    RELEVANCE_MODE,
    RELEVANCE_THRESHOLD,
)
from backend.database import get_cached_analysis, save_analysis_to_cache


# Streaming Generator

async def analysis_generator(text: str, published_date: str = None, today_date: str = None, page_url: str = "", skip_cache: bool = False):
    """Yields chunks of data as they become available."""
    if not today_date:
        today_date = date.today().isoformat()

    print(f"\n[Analysis Generator] Today: {today_date} | Published: {published_date} | Page URL: {page_url} | Version: {PROMPT_VERSION}", flush=True)

    # Check cache with composite cache key
    cache_version_key = f"{PROMPT_VERSION}:{COUNTERPOINT_MODEL}:{RELEVANCE_MODE}:{RELEVANCE_THRESHOLD}:{JUDGE_MODE}:{JUDGE_MODEL}"
    if not skip_cache:
        cached = await asyncio.to_thread(get_cached_analysis, text, cache_version_key)
        if cached:
            yield json.dumps({"status": "complete", "data": cached}) + "\n"
            return

    # Launch Summary and Claim Extraction concurrently
    yield json.dumps({"status": "progress", "message": "Analyzing content & extracting claims..."}) + "\n"
    summary_task = asyncio.create_task(agent_summarize(text))
    claims_task = asyncio.create_task(agent_extract_claims(text, published_date=published_date, today_date=today_date))

    # Await and stream summary as soon as it's ready
    summary = await summary_task
    yield json.dumps({"status": "partial_summary", "summary": summary}) + "\n"

    # Await claims (already running in parallel)
    claims_raw = await claims_task
    
    if not claims_raw:
        msg = "No strongly debatable claims found." if PROMPT_VERSION in ("v2", "v3", "v4", "v5", "v6") else "No claims found."
        yield json.dumps({"status": "no_claims", "message": msg}) + "\n"
        return

    total_claims = len(claims_raw)
    yield json.dumps({
        "status": "progress",
        "message": f"Checking {total_claims} claims...",
        "total_claims": total_claims
    }) + "\n"

    # Process each claim: research facts with Tavily and verify evidence
    async def process_single_claim(claim_item, order_index: int):
        if isinstance(claim_item, dict):
            claim_text = claim_item.get("claim", "")
            claim_kind = claim_item.get("claim_kind", "factual")
            search_query = claim_item.get("search_query", claim_text)
            settling_evidence = claim_item.get("settling_evidence", "")
            time_bound = bool(claim_item.get("time_bound", False))
            deadline = claim_item.get("deadline", None)
        else:
            claim_text = str(claim_item)
            claim_kind = "factual"
            search_query = claim_text
            settling_evidence = ""
            time_bound = False
            deadline = None

        current_year = date.today().year
        deadline_passed = False
        if time_bound and deadline:
            try:
                deadline_year = int(str(deadline).strip()[:4])
                if deadline_year < current_year:
                    deadline_passed = True
            except:
                pass

        if PROMPT_VERSION == "v6":
            if claim_kind == "contested":
                res = await agent_perspective_v6(claim_text, search_query, page_url=page_url)
                show_card = res.get("show_card", False)
                hidden_reason = res.get("hidden_reason", "")
            else:
                res = await agent_rag_and_counterpoint_v3(claim_text, search_query, page_url=page_url)
                res["claim_kind"] = "factual"
                stance = res.get("stance", "insufficient")
                show_card = (stance == "contested" and len(res.get("sources", [])) >= 1)
                hidden_reason = "" if show_card else f"Factual claim stance '{stance}' (sources did not conflict)"
                res["show_card"] = show_card
                res["hidden_reason"] = hidden_reason
        else:
            res = await agent_rag_and_counterpoint(claim_text, search_query, settling_evidence, today_date, page_url=page_url)
            stance = res.get("stance", "contested" if PROMPT_VERSION == "v1" else "insufficient")
            show_card = (stance == "contested" and len(res.get("sources", [])) >= 1)
            hidden_reason = "" if show_card else f"Stance '{stance}'"
            res["show_card"] = show_card
            res["hidden_reason"] = hidden_reason

        counterpoint_text = res.get("summary") or res.get("argument") or res.get("counterpoint", "")
        sources_text = res.get("sources_text", "")
        cited_sources_info = res.get("cited_sources_info", [])
        if not cited_sources_info and res.get("sources"):
            # Fallback for any pipeline version that doesn't build cited_sources_info
            for s_url in res.get("sources", []):
                cited_sources_info.append({"url": s_url, "publish_date": "unknown", "content": ""})

        judge_output = None

        # Judge step
        # If card is otherwise displayable and JUDGE_MODE != 'off', invoke agent_judge_card
        if show_card and JUDGE_MODE != "off":
            judge_output = await agent_judge_card(claim_text, counterpoint_text, cited_sources_info, today_date=today_date)
            judge_direction = judge_output.get("direction", "for")
            judge_scope = judge_output.get("same_topic_and_scope", "no")
            judge_period = judge_output.get("evidence_period_matches", "unclear")
            judge_passes_enforce = judge_output.get("passes_enforce", False)
            source_dates_used = judge_output.get("source_dates", [])

            if JUDGE_MODE == "enforce":
                # In enforce mode show a card ONLY if direction is "against", scope is "yes", and period is not "no"
                if not judge_passes_enforce:
                    show_card = False
                    hidden_reason = f"Judge enforce failed: direction={judge_direction}, scope={judge_scope}, period={judge_period} (dates: {source_dates_used})"
            else: # JUDGE_MODE == "log"
                hypothetical = "PASS" if judge_passes_enforce else "HIDE"
                print(f"  ⚖️ [Judge Log (dry-run)]: {hypothetical} | direction={judge_direction}, scope={judge_scope}, period={judge_period} (latency: {judge_output.get('latency', 0):.2f}s)", flush=True)
                print(f"     📅 [Dates used]: Today={today_date} | Sources={source_dates_used}", flush=True)

        stance = res.get("stance", "contested" if PROMPT_VERSION == "v1" else "insufficient")
        raw_output = res.get("raw_agent_output", res)
        tavily_count = res.get("tavily_count", 0)
        key_quote = res.get("key_quote", None)
        measures = res.get("measures", None)
        verifier_output = res.get("verifier_output", None)

        # Logging per claim (whether it was shown or hidden and the reason):
        model_used = res.get("model_used", None)
        latency = res.get("latency", None)
        print(f"\n[Claim {order_index + 1}/{total_claims}]: {claim_text}", flush=True)
        if model_used is not None and latency is not None:
            print(f"  • Model: {model_used} (latency: {latency:.2f}s)", flush=True)
        if judge_output is not None:
            print(f"  • Judge ({judge_output.get('model_used')}): {json.dumps(judge_output)}", flush=True)
        if PROMPT_VERSION == "v6":
            print(f"  • Claim kind: {claim_kind}", flush=True)
            print(f"  • Search query: {search_query}", flush=True)
            print(f"  • Tavily count: {tavily_count}", flush=True)
            raw_str = json.dumps(raw_output) if isinstance(raw_output, dict) else str(raw_output)
            print(f"  • Raw agent output: {raw_str}", flush=True)
        else:
            print(f"  • Tavily count: {tavily_count}", flush=True)
            if key_quote is not None:
                print(f"  • Key quote: '{key_quote}'", flush=True)
            if verifier_output is not None:
                print(f"  • Verifier: {json.dumps(verifier_output)}", flush=True)

        if show_card:
            print(f"  • UI Decision: SHOWN on UI (displayable counterpoint, {len(res.get('sources', []))} sources)\n", flush=True)
        else:
            print(f"  • UI Decision: HIDDEN from UI ({hidden_reason})\n", flush=True)

        return {
            "order_index": order_index,
            "claim": claim_text,
            "claim_kind": claim_kind,
            "counterpoint": counterpoint_text or "Analysis failed.",
            "sources": res.get("sources", []),
            "stance": stance,
            "consensus": res.get("consensus", None),
            "who_argues": res.get("who_argues", None),
            "argument": res.get("argument", None),
            "show_card": show_card,
            "hidden_reason": hidden_reason,
            "judge_output": judge_output,
            "time_bound": time_bound,
            "deadline": deadline,
            "deadline_passed": deadline_passed,
        }

    claim_tasks = [asyncio.create_task(process_single_claim(c, idx)) for idx, c in enumerate(claims_raw)]
    
    full_claims_data = []
    completed_count = 0
    shown_cards_streamed = 0
    max_cards = 3 if JUDGE_MODE == "enforce" else 5

    # Stream each claim to the frontend the instant it is ready!
    for coro in asyncio.as_completed(claim_tasks):
        claim_obj = await coro
        
        # Enforce max card cap
        if claim_obj.get("show_card", False):
            if shown_cards_streamed >= max_cards:
                claim_obj["show_card"] = False
                claim_obj["hidden_reason"] = f"Capped at max {max_cards} cards"
            else:
                shown_cards_streamed += 1

        full_claims_data.append(claim_obj)
        completed_count += 1
        yield json.dumps({
            "status": "claim_ready",
            "claim": claim_obj,
            "progress": f"Checking {total_claims} claims..."
        }) + "\n"

    # Sort full_claims_data back to original order for final payload and caching
    full_claims_data.sort(key=lambda x: x.get("order_index", 0))

    # Final payload
    final_data = {"summary": summary, "claims": full_claims_data}
    
    # Save to Cache with composite cache key
    await asyncio.to_thread(save_analysis_to_cache, text, final_data, cache_version_key)
    
    yield json.dumps({"status": "complete", "data": final_data}) + "\n"


