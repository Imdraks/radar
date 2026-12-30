"""Exercise cookie choices in local Chromium with an intercepted Google tag."""

import asyncio
import os
from datetime import datetime, timezone
from urllib.parse import urlparse
from playwright.async_api import async_playwright, expect

BASE = os.getenv("RADAR_UI_BASE_URL", "http://localhost:3000")
ANALYTICS_ID = os.getenv("RADAR_TEST_ANALYTICS_ID")
if urlparse(BASE).hostname not in {"localhost", "127.0.0.1"}:
    raise RuntimeError("Local test only")


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            executable_path=os.getenv("RADAR_BROWSER_PATH"), args=["--no-sandbox"]
        )
        context = await browser.new_context()
        requests = []

        async def intercept(route):
            requests.append(route.request.url)
            await route.fulfill(content_type="text/javascript", body="/* Local analytics fixture */")

        await context.route("https://www.googletagmanager.com/**", intercept)
        page = await context.new_page()
        if ANALYTICS_ID:
            for path in ("/login", "/cookies"):
                await page.goto(BASE + path, wait_until="networkidle")
                await expect(page.get_by_role("complementary", name="Choix des cookies")).to_have_count(0)
                assert await page.evaluate("localStorage.getItem('cookie-consent')") is None
            assert not requests, "Analytics loaded outside the measured pages before consent"
            await page.get_by_role("button", name="Préférences cookies", exact=True).click()
            await expect(page.get_by_role("complementary", name="Choix des cookies")).to_be_visible()
            await page.get_by_role("button", name="Tout refuser", exact=True).click()
            assert not requests
            await page.evaluate("localStorage.removeItem('cookie-consent')")
            print("PASS consent: no unsolicited prompt outside measured pages; preferences remain available", flush=True)

            await page.goto(BASE + "/?consent_test=private-query", wait_until="networkidle")
            await page.get_by_role("button", name="Tout refuser", exact=True).wait_for()
            assert not requests, "Analytics loaded before a choice"
            await page.get_by_role("button", name="Tout refuser", exact=True).click()
            await page.reload(wait_until="networkidle")
            assert not requests, "Analytics loaded after refusal"
            await page.get_by_role("button", name="Préférences cookies", exact=True).click()
            await page.get_by_role("button", name="Personnaliser", exact=True).click()
            choice = page.get_by_role("checkbox", name="Mesure d’audience Google Analytics", exact=False)
            await expect(choice).not_to_be_checked()
            print("PASS consent: no analytics before choice/after refusal; preferences can reopen", flush=True)

            await choice.check()
            await page.get_by_role("button", name="Enregistrer mes choix", exact=True).click()
            await page.wait_for_function(
                "window.dataLayer?.some(entry => entry[1] === 'page_view')"
            )
            assert requests == [f"https://www.googletagmanager.com/gtag/js?id={ANALYTICS_ID}"]
            assert await page.evaluate(
                "window.dataLayer.find(entry => entry[1] === 'page_view')[2].page_location"
            ) == BASE + "/"

            private_page = await context.new_page()
            await private_page.goto(BASE + "/login?consent_test=private-query", wait_until="networkidle")
            assert len(requests) == 1, "Analytics loaded on an authentication page"
            await private_page.close()

            disabled_property = f"ga-disable-{ANALYTICS_ID}"
            await page.get_by_role("link", name="Accéder à mon espace", exact=True).click()
            await page.wait_for_url("**/login")
            await page.wait_for_function("key => window[key] === true", arg=disabled_property)
            assert await page.evaluate(
                "window.dataLayer.filter(entry => entry[1] === 'page_view').length"
            ) == 1, "Client navigation into login emitted a page view"

            second = await context.new_page()
            await second.goto(BASE + "/pricing", wait_until="networkidle")
            await second.wait_for_function(
                "window.dataLayer?.some(entry => entry[1] === 'page_view')"
            )
            assert await second.evaluate("key => window[key]", disabled_property) is False
            await context.add_cookies([
                {"name": "_ga", "value": "fixture", "url": BASE},
                {"name": "radar_test_essential", "value": "fixture", "url": BASE},
            ])

            await page.get_by_role("button", name="Préférences cookies", exact=True).click()
            await page.get_by_role("button", name="Tout refuser", exact=True).click()
            for open_page in (page, second):
                await open_page.wait_for_function("key => window[key] === true", arg=disabled_property)
            cookies = {cookie["name"] for cookie in await context.cookies()}
            assert "_ga" not in cookies and "radar_test_essential" in cookies
            await second.reload(wait_until="networkidle")
            assert len(requests) == 2, "Analytics loaded again after withdrawal"
            print("PASS consent: public opt-in, no query or login tracking, withdrawal across tabs", flush=True)

            expiry_context = await browser.new_context()
            await expiry_context.route("https://www.googletagmanager.com/**", intercept)
            expiry_page = await expiry_context.new_page()
            await expiry_page.clock.install(time=datetime(2027, 6, 30, 18, 59, tzinfo=timezone.utc))
            await expiry_page.goto(BASE + "/", wait_until="networkidle")
            await expiry_page.get_by_role("button", name="Tout accepter", exact=True).click()
            await expiry_page.wait_for_function(
                "window.dataLayer?.some(entry => entry[1] === 'page_view')"
            )
            await expiry_page.evaluate("""() => {
                const choice = JSON.parse(localStorage.getItem('cookie-consent'));
                choice.chosenAt = '2026-12-31T19:00:00Z';
                localStorage.setItem('cookie-consent', JSON.stringify(choice));
            }""")
            await expiry_page.reload(wait_until="networkidle")
            await expiry_page.wait_for_function(
                "window.dataLayer?.some(entry => entry[1] === 'page_view')"
            )
            await expiry_context.add_cookies([
                {"name": "_ga", "value": "fixture", "url": BASE},
                {"name": "radar_test_essential", "value": "fixture", "url": BASE},
            ])

            await expiry_page.clock.fast_forward(30_000)
            assert await expiry_page.evaluate("key => window[key]", disabled_property) is False
            await expiry_page.clock.fast_forward(40_000)
            await expect(expiry_page.get_by_role("button", name="Tout refuser", exact=True)).to_be_visible()
            assert await expiry_page.evaluate("key => window[key]", disabled_property) is True
            cookies = {cookie["name"] for cookie in await expiry_context.cookies()}
            assert "_ga" not in cookies and "radar_test_essential" in cookies
            await expiry_context.close()
            print("PASS consent: expiry stops analytics in a tab left open", flush=True)
            mobile = await browser.new_context(
                viewport={"width": 320, "height": 360}, is_mobile=True, has_touch=True
            )
            await mobile.route("https://www.googletagmanager.com/**", intercept)
            await mobile.add_init_script("localStorage.setItem('access_token', 'TEST-consent-mandate')")
            await mobile.route("**/api/v1/auth/me", lambda route: route.fulfill(json={
                "id": 1, "email": "facturation@example.test", "full_name": "Recette Radar", "role": "admin",
            }))
            await mobile.route("**/api/v1/billing/invoices/1/sepa-mandate/prepare*", lambda route: route.fulfill(json={
                "reference": "SEPA-TEST", "signed_at": None, "debtor_name": "Client de recette", "blocked_reason": None,
                "bank_details": {"iban_issue": "invalid", "bic": "TESTDEFF"},
            }))
            request_count = len(requests)
            short_page = await mobile.new_page()
            await short_page.goto(BASE + "/factures/1/mandat-sepa", wait_until="networkidle")
            await expect(short_page.get_by_role("heading", name="Coordonnées bancaires")).to_be_visible()
            await expect(short_page.get_by_role("complementary", name="Choix des cookies")).to_have_count(0)
            notice = short_page.get_by_role("link", name="Confidentialité du mandat SEPA", exact=True)
            await expect(notice).to_have_attribute("href", "/privacy#mandats-sepa")
            async with short_page.expect_popup() as notice_popup:
                await notice.tap()
            notice_page = await notice_popup.value
            await expect(notice_page.locator("#mandats-sepa").get_by_role("heading", name="Mandats de prélèvement SEPA")).to_be_visible()
            await notice_page.close()
            iban = short_page.get_by_role("textbox", name="IBAN", exact=True)
            await expect(iban).to_have_value("")
            await expect(iban).to_have_accessible_description("L’IBAN enregistré sur la fiche client est incomplet ou invalide. Saisissez l’IBAN complet figurant sur son RIB.")
            await expect(short_page.get_by_role("textbox", name="BIC, si demandé", exact=True)).to_have_value("TESTDEFF")
            await iban.fill("DE89 3704 0044 0532 0130 00")
            assert not await short_page.evaluate("localStorage.getItem('cookie-consent')")
            assert len(requests) == request_count
            print("PASS consent: authenticated mobile mandate remains usable without a cookie choice", flush=True)

            await short_page.goto(BASE + "/", wait_until="networkidle")
            heading = short_page.get_by_role("heading", name="Respect de votre vie privée", exact=True)
            await expect(heading).to_be_in_viewport(ratio=1)
            await short_page.get_by_role("button", name="Personnaliser", exact=True).tap()
            await expect(heading).to_be_in_viewport(ratio=1)
            await short_page.get_by_role("button", name="Tout refuser", exact=True).tap()
            await expect(heading).to_be_hidden()
            assert len(requests) == request_count, "Analytics loaded in the mobile refusal flow"
            await mobile.close()
            print("PASS consent: notice and refusal accessible on a short mobile viewport", flush=True)
        else:
            await context.add_cookies([
                {"name": "_ga", "value": "fixture", "url": BASE},
                {"name": "radar_test_essential", "value": "fixture", "url": BASE},
            ])
            for path in ("/", "/pricing", "/login", "/cookies"):
                await page.goto(BASE + path, wait_until="networkidle")
                await expect(page.get_by_role("complementary", name="Choix des cookies")).to_have_count(0)
                await expect(page.get_by_role("button", name="Préférences cookies", exact=True)).to_have_count(0)
                assert await page.evaluate("localStorage.getItem('cookie-consent')") is None
            await expect(page.get_by_text("La mesure d’audience facultative est désactivée sur cette installation.")).to_be_visible()
            cookies = {cookie["name"] for cookie in await context.cookies()}
            assert "_ga" not in cookies and "radar_test_essential" in cookies
            assert not requests, "Analytics loaded without a measurement ID"
            print("PASS consent: inactive analytics has no consent prompt and clears old analytics cookies", flush=True)

        await browser.close()


asyncio.run(main())
