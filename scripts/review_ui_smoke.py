"""Verify public review requests and navigation between links in one local tab."""

import asyncio
import os
from urllib.parse import urlparse

from playwright.async_api import async_playwright, expect


BASE = os.getenv("RADAR_UI_BASE_URL", "http://localhost:3000")
if urlparse(BASE).hostname not in {"localhost", "127.0.0.1"}:
    raise RuntimeError("Local test only")


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            executable_path=os.getenv("RADAR_BROWSER_PATH"), args=["--no-sandbox"]
        )
        page = await browser.new_page(viewport={"width": 390, "height": 844})
        await page.add_init_script(
            """localStorage.setItem('cookie-consent', JSON.stringify({
                version: '2026-11-13', chosenAt: new Date().toISOString(), analytics: 'denied'
            }));"""
        )
        await page.context.add_cookies(
            [
                {"name": "radar_review_fixture", "value": "session", "url": BASE, "httpOnly": True},
                {"name": "XSRF-TOKEN", "value": "fixture", "url": BASE},
            ]
        )
        requests = []
        decisions = []
        sent_context = set()
        names = {"test-first": "Premier livrable", "test-second": "Deuxième livrable"}

        async def record_context(request):
            headers = await request.all_headers()
            sent_context.update(headers.keys() & {"cookie", "x-xsrf-token", "authorization", "referer"})

        async def resolve(route):
            await record_context(route.request)
            token = route.request.post_data_json["token"]
            requests.append(token)
            if token == "test-revoked":
                await route.fulfill(status=410, json={"detail": "Lien expiré ou désactivé"})
                return
            await route.fulfill(
                json={
                    "name": names[token],
                    "link": "https://example.com/livrable",
                    "status": "pending",
                    "expires_at": "2030-01-01T00:00:00Z",
                }
            )

        async def decide(route):
            await record_context(route.request)
            decisions.append(route.request.post_data_json)
            await route.fulfill(json={"status": "approved"})

        await page.route("**/api/v1/review/resolve", resolve)
        await page.route("**/api/v1/review/decide", decide)
        await page.goto(f"{BASE}/review#token=test-first", wait_until="domcontentloaded")
        await expect(page.get_by_role("heading", name="Premier livrable")).to_be_visible()
        name = page.get_by_label("Votre nom")
        feedback = page.get_by_label("Votre retour")
        await name.fill("Client de recette")
        await feedback.fill("Commentaire du premier lien")

        await page.goto(f"{BASE}/review#token=test-second", wait_until="domcontentloaded")
        await expect(page.get_by_role("heading", name="Deuxième livrable")).to_be_visible()
        await expect(name).to_have_value("")
        await expect(feedback).to_have_value("")
        assert await page.evaluate("location.hash") == ""
        await name.fill("Client de recette")
        await page.get_by_role("button", name="Valider ce livrable").click()
        await expect(page.get_by_role("status")).to_have_text("Votre validation a été enregistrée.")

        await page.goto(f"{BASE}/review#token=test-revoked", wait_until="domcontentloaded")
        await expect(
            page.get_by_role("alert").filter(has_text="Lien expiré ou désactivé")
        ).to_be_visible()
        await expect(page.get_by_role("link", name="Consulter le livrable")).to_have_count(0)
        assert await page.evaluate("location.hash") == ""
        assert requests == ["test-first", "test-second", "test-revoked"]
        assert decisions == [
            {"token": "test-second", "name": "Client de recette", "feedback": "", "decision": "approved"}
        ]
        assert not sent_context, sorted(sent_context)
        print("PASS public review: link switching, decision and anonymous request context", flush=True)
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
