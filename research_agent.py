import os
import json
import time
import asyncio
from typing import List, Literal
from dotenv import load_dotenv
from pydantic import BaseModel, Field
from composio import Composio
from google import genai

load_dotenv()

composio = Composio(api_key=os.environ["COMPOSIO_API_KEY"])
gemini = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
USER_ID = "default"

# Put newest Gemini 3.x models FIRST (avoid deprecated 2.5 models)
MODELS_POOL = [
    "gemini-3.8-flash",
    "gemini-3.1-pro-preview",
    "gemini-3.1-flash-lite-preview",
    "gemini-3.0-flash",
]
try:
    discovered = []
    for m in gemini.models.list():
        name = m.name.replace("models/", "")
        if "gemini-3" in name and ("flash" in name or "pro" in name) and "image" not in name and "tts" not in name:
            discovered.append(name)
    if discovered:
        MODELS_POOL = list(dict.fromkeys(discovered + MODELS_POOL))
except Exception:
    pass

print(f"Models priority list: {MODELS_POOL}")


class AppResearch(BaseModel):
    app_id: int
    app_name: str
    category: str
    one_line_summary: str
    auth_methods: List[Literal["OAuth2", "API Key", "Basic", "Bearer/Token", "HMAC/Signature", "No Public Auth", "Other"]]
    access_type: Literal["Self-Serve (Free/Trial)", "Paid Plan Required", "Admin/Approval Gate", "Partner / Sales Gated", "Open Source / Local"]
    api_surface: str
    existing_mcp: str
    buildability_verdict: Literal["Ready Today", "Ready (Paid/Account Needed)", "Blocked - Partner/Sales Gate", "Blocked - No Public API"]
    main_blocker: str
    evidence_url: str
    confidence_score: int = Field(ge=1, le=10)
    pass1_verdict: str = ""
    verification_status: str = ""


with open("apps_100.json", "r", encoding="utf-8") as f:
    APPS = json.load(f)


def search_web(query: str) -> str:
    try:
        res = composio.tools.execute(
            "COMPOSIO_SEARCH_SEARCH",
            arguments={"query": query, "num_results": 5},
            user_id=USER_ID,
        )
        return json.dumps(res)[:7000]
    except Exception as e:
        return f"Search error: {e}"


def scrape_doc(url: str) -> str:
    try:
        res = composio.tools.execute(
            "COMPOSIO_SEARCH_FETCH_URL_CONTENT",
            arguments={"url": url},
            user_id=USER_ID,
        )
        return str(res)[:10000]
    except Exception as e:
        return f"Scrape error: {e}"


def ask_gemini(prompt: str) -> AppResearch:
    for attempt in range(10):
        current_model = MODELS_POOL[attempt % len(MODELS_POOL)]
        try:
            response = gemini.models.generate_content(
                model=current_model,
                contents=prompt,
                config={
                    "response_mime_type": "application/json",
                    "response_schema": AppResearch,
                },
            )
            return AppResearch.model_validate_json(response.text)
        except Exception as e:
            err_msg = str(e)
            if "404" in err_msg:
                # Immediately skip deprecated model without waiting
                continue
            if attempt == 9:
                raise
            wait_sec = 4 + attempt
            print(f"[{current_model}] busy/rate-limited, retrying in {wait_sec}s...")
            time.sleep(wait_sec)
    raise RuntimeError("No working Gemini model responded.")


async def process_app(app: dict, sem: asyncio.Semaphore) -> dict:
    async with sem:
        print(f"[{app['id']}/100] Researching {app['name']}...")
        q1 = f"{app['name']} {app['hint']} developer API documentation authentication OAuth2 API key"
        q2 = f"{app['name']} API access self serve pricing partner gated MCP server"
        s1, s2 = await asyncio.gather(
            asyncio.to_thread(search_web, q1),
            asyncio.to_thread(search_web, q2)
        )

        p1_prompt = f"""
        Analyze '{app['name']}' (Category: {app['cat']}, Hint: {app['hint']}) for building an AI agent toolkit.
        Rules:
        - Base answers strictly on the search results below.
        - If self-serve developer signup vs sales/partner gate is not 100% clear, set confidence_score <= 6.
        - Provide the real developer docs URL in evidence_url.
        Search Results:
        {s1}
        {s2}
        """
        rec = await asyncio.to_thread(ask_gemini, p1_prompt)
        rec.pass1_verdict = f"{rec.buildability_verdict} ({rec.access_type})"

        # PASS 2: Automated Verification Loop on uncertain or gated apps
        if rec.confidence_score < 8 or "Blocked" in rec.buildability_verdict or "Paid" in rec.access_type:
            if rec.evidence_url.startswith("http"):
                doc_content = await asyncio.to_thread(scrape_doc, rec.evidence_url)
                p2_prompt = f"""
                VERIFICATION PASS: Read the scraped documentation below and verify the Pass 1 extraction.
                Pass 1 Record: {rec.model_dump_json()}
                Scraped Doc Content: {doc_content}

                Verify:
                1. Are the auth_methods accurate according to the doc?
                2. Can a developer get API credentials self-serve, or is it gated behind paid plans / sales / approval?
                Correct any mistakes and set confidence_score to 9 if confirmed.
                """
                rec2 = await asyncio.to_thread(ask_gemini, p2_prompt)
                rec2.pass1_verdict = rec.pass1_verdict
                if rec2.buildability_verdict != rec.buildability_verdict or rec2.access_type != rec.access_type:
                    rec2.verification_status = f"Corrected in Pass 2 (was: {rec.pass1_verdict})"
                else:
                    rec2.verification_status = "Verified in Pass 2 via Doc Scrape"
                await asyncio.sleep(2)
                return rec2.model_dump()

        rec.verification_status = "High Confidence in Pass 1"
        await asyncio.sleep(2)
        return rec.model_dump()


async def main():
    sem = asyncio.Semaphore(3)  # Runs 3 apps at a time (~3-4 minutes total)
    results = []
    tasks = [process_app(a, sem) for a in APPS]
    for coro in asyncio.as_completed(tasks):
        res = await coro
        results.append(res)
        # Sort by app_id and save incrementally after every app
        results.sort(key=lambda x: x["app_id"])
        with open("verified_100_apps.json", "w", encoding="utf-8") as f:
            json.dump(results, f, indent=2)
    print(f"All {len(results)} apps completed! Saved to verified_100_apps.json")


if __name__ == "__main__":
    asyncio.run(main())