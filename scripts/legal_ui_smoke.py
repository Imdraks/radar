"""Local-only legal workflow browser regression. Every server response is an explicit fixture."""

import asyncio, json, os, io
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from uuid import UUID
from zipfile import ZipFile
from playwright.async_api import async_playwright, expect

BASE = os.environ.get("RADAR_UI_BASE_URL", "http://127.0.0.1:3000")
if urlparse(BASE).hostname not in {"localhost", "127.0.0.1"}:
    raise RuntimeError("Legal fixtures only target a local test instance")


def rights_row(identifier, status, due="2000-02-01T10:00:00", response=None):
    return {
        "id": identifier, "user_id": 42, "workspace_id": None,
        "kind": "access", "scope": "personal", "status": status, "details": "Demande fictive",
        "created_at": "2000-01-01T10:00:00", "response_due_at": due, "response": response,
    }


async def check_public_rights(browser, width, height, edit_before_retry=False):
    context = await browser.new_context(viewport={"width": width, "height": height}, locale="fr-FR")
    await context.add_cookies([{
        "name": "radar_access", "value": "synthetic-browser-session",
        "url": BASE, "httpOnly": True,
    }])
    await context.add_init_script(
        "localStorage.setItem('cookie-consent',JSON.stringify({version:'2026-11-13',"
        "chosenAt:new Date().toISOString(),analytics:'denied'}))"
    )
    expected = {
        "email": "visitor@example.test", "kind": "objection", "details": "Demande fictive",
        "privacy_notice_version": "2026-11-13",
    }
    submitted = []
    submission_keys = []

    async def intake(route):
        assert route.request.method == "POST"
        headers = await route.request.all_headers()
        assert "cookie" not in headers and "authorization" not in headers
        assert "x-radar-proof" not in headers
        key = headers["idempotency-key"]
        assert UUID(key).version == 4
        submission_keys.append(key)
        submitted.append(route.request.post_data_json)
        if len(submitted) == 1:
            await route.abort()
        else:
            await route.fulfill(status=201, json={"id": 38})

    await context.route("**/api/v1/privacy/public-requests", intake)
    page = await context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    try:
        await page.goto(BASE + "/privacy")
        await page.get_by_role("link", name="formulaire sans compte").click()
        form = page.get_by_role("form", name="Exercer vos droits sans compte")
        assert await form.get_by_role("textbox").count() == 2
        await form.get_by_label("Adresse e-mail de réponse").fill(expected["email"])
        await form.get_by_label("Droit à exercer").select_option(expected["kind"])
        await form.get_by_label("Précisions facultatives").fill(expected["details"])
        await form.get_by_role("button", name="Envoyer la demande").click()
        await expect(form.get_by_role("alert")).to_contain_text("n’a pas pu être confirmée")
        await expect(form.get_by_label("Adresse e-mail de réponse")).to_have_value(expected["email"])
        await expect(form.get_by_label("Précisions facultatives")).to_have_value(expected["details"])
        repeated = expected
        if edit_before_retry:
            repeated = {**expected, "details": "Demande fictive complétée"}
            await form.get_by_label("Précisions facultatives").fill(repeated["details"])
        await form.get_by_role("button", name="Envoyer la demande").click()
        receipt = page.get_by_role("status").filter(has_text="Référence n°38")
        await expect(receipt).to_be_focused()
        assert submitted == [expected, repeated], submitted
        assert len(set(submission_keys)) == (2 if edit_before_retry else 1)
        assert await page.evaluate(
            "(key) => !JSON.stringify(localStorage).includes(key) && !JSON.stringify(sessionStorage).includes(key)",
            submission_keys[0],
        )
        assert "#demande-sans-compte" in page.url and expected["email"] not in page.url
        assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert not errors, errors
        print(f"PASS public rights submission {width}px: pending draft, idempotency, privacy and receipt")
    finally:
        await context.close()


async def check_personal_rights(browser, method, viewport):
    context = await browser.new_context(viewport=viewport, locale="fr-FR")
    await context.add_init_script(
        "localStorage.setItem('opportunities-radar-welcome-shown-v2','true');"
        "localStorage.setItem('cookie-consent',JSON.stringify({version:'2026-11-13',"
        "chosenAt:new Date().toISOString(),analytics:'denied'}))"
    )
    setup_pending = method == "password_setup"
    session = {"access_token": "fixture-access", "refresh_token": "fixture-refresh"}
    request_payload = {"kind": "access", "scope": "personal", "details": "Demande fictive"}
    requests = []
    submission_keys = []
    subscription_denied = asyncio.Event()

    async def api(route):
        nonlocal setup_pending
        url = urlparse(route.request.url)
        path = url.path.removeprefix("/api/v1")
        status = 200
        response_headers = {}
        if path == "/auth/setup-check":
            data = {"needs_setup": False}
        elif path == "/auth/sso/providers":
            data = {"providers": [{"id": "google", "name": "Google", "enabled": True}]}
        elif path == "/auth/sso/google/init":
            callback = (
                "/login#mfa_token=fixture-challenge"
                if method == "google_mfa"
                else "/auth/callback#access_token=fixture-access&refresh_token=fixture-refresh"
            )
            data = {"auth_url": BASE + callback}
        elif path in {"/auth/mfa/trusted/complete", "/auth/mfa/options"}:
            data = {"trusted": False, "methods": ["totp"], "destinations": {}}
        elif path == "/auth/mfa/status":
            data = {
                "enabled": False, "methods": [], "destinations": {},
                "available": {"totp": True}, "has_backup_codes": False,
            }
        elif path == "/auth/login" and method == "password_mfa":
            data = {"requires_2fa": True, "temp_token": "fixture-challenge", "methods": ["totp"]}
        elif path in {"/auth/login", "/auth/mfa/complete"}:
            data = session
        elif path == "/auth/browser/session":
            data = {}
        elif path == "/auth/me":
            data = {
                "id": 42, "email": "privacy@example.test", "full_name": "Compte fictif",
                "role": "user", "is_active": True, "is_collaborator": True,
                "security_setup_pending": setup_pending,
            }
        elif path == "/auth/account/setup/complete":
            setup_pending = False
            data = {}
        elif path == "/auth/account/workspaces":
            data = []
        elif path == "/subscription/current":
            status, data = 403, {"detail": "NO_WORKSPACE_ACCESS"}
            subscription_denied.set()
        elif path == "/privacy/requests":
            if route.request.method == "POST":
                assert not url.query, "Personal request must not target a workspace"
                requests.append(route.request.post_data_json)
                submission_keys.append(UUID(route.request.headers["idempotency-key"]))
                if method == "password" and len(requests) == 1:
                    await route.abort()
                    return
                status, data = 201, {"id": 42}
            elif method == "password":
                offset = parse_qs(url.query).get("offset", ["0"])[0]
                assert offset in {"0", "20"}
                response_headers["X-Radar-Has-More"] = "true" if offset == "0" else "false"
                data = [rights_row(41 if offset == "0" else 31, "answered", response="Réponse archivée")]
            else:
                data = []
        else:
            data = {}
        await route.fulfill(status=status, json=data, headers=response_headers)

    await context.route("**/api/**", api)
    await context.route("https://www.googletagmanager.com/**", lambda route: route.abort())
    page = await context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    try:
        await page.goto(BASE + "/privacy")
        await page.get_by_role("link", name="Données et droits", exact=True).click()
        await expect(page).to_have_url(BASE + "/login?intent=privacy", timeout=10000)
        if method.startswith("google"):
            await page.get_by_role("button", name="Continuer avec Google").click()
        else:
            await page.get_by_label("Email", exact=True).fill("privacy@example.test")
            await page.get_by_label("Mot de passe", exact=True).fill("Fixture-Password-Only!")
            await page.get_by_role("button", name="Se connecter", exact=True).click()
            if method == "password_setup":
                await expect(page).to_have_url(BASE + "/account/setup?intent=privacy")
                await page.get_by_role("button", name="Plus tard", exact=True).click()
        if method.endswith("_mfa"):
            await page.get_by_label("Code à 6 chiffres", exact=True).fill("123456")
            await page.get_by_role("button", name="Vérifier", exact=True).click()
        await expect(page).to_have_url(BASE + "/settings/privacy", timeout=10000)
        await asyncio.wait_for(subscription_denied.wait(), timeout=10)
        await expect(page.get_by_role("heading", name="Données et droits", exact=True)).to_be_visible()
        await expect(page.get_by_role("heading", name="Restitution des données du workspace")).to_have_count(0)
        await expect(page.get_by_label("Objet", exact=True).locator("option[value=cancellation]")).to_have_count(0)
        await expect(page.get_by_label("Objet", exact=True).locator("option[value=switching]")).to_have_count(0)
        await expect(page.get_by_label("Périmètre", exact=True).locator("option[value=workspace]")).to_have_count(0)
        details = page.get_by_label("Précisions facultatives")
        submit = page.get_by_role("button", name="Enregistrer la demande")
        await details.fill(request_payload["details"])
        await submit.click()
        if method == "password":
            await expect(page.get_by_role("status").filter(has_text="La réception n’a pas pu être confirmée")).to_be_visible()
            await expect(details).to_have_value(request_payload["details"])
            await submit.click()
        await expect(page.get_by_role("status").filter(has_text="Demande n°42 enregistrée")).to_be_visible()
        if method == "password":
            assert requests == [request_payload, request_payload]
            assert len(set(submission_keys)) == 1
            await page.get_by_role("button", name="Page suivante").click()
            await expect(page.get_by_role("heading", name="N°31 · Accès · Réponse disponible")).to_be_visible()
            await expect(page.get_by_role("button", name="Page suivante")).to_be_disabled()
            await page.get_by_role("button", name="Page précédente").click()
            await expect(page.get_by_role("heading", name="N°41 · Accès · Réponse disponible")).to_be_visible()
        else:
            assert requests == [request_payload], requests
        if method == "password_setup":
            for entry in ["/account/workspaces", "/no-workspace"]:
                await page.goto(BASE + entry)
                await page.get_by_role("link", name="Données et droits", exact=True).click()
                await expect(page.get_by_role("heading", name="Données et droits", exact=True)).to_be_visible()
        assert not errors, errors
        print(f"OK privacy without workspace via {method}, {viewport['width']} × {viewport['height']}")
    finally:
        await context.close()


async def check_operator_history(browser, width, height):
    context = await browser.new_context(viewport={"width": width, "height": height}, locale="fr-FR")
    await context.add_init_script(
        "localStorage.setItem('access_token','test-operator');"
        "localStorage.setItem('cookie-consent',JSON.stringify({version:'2026-11-13',"
        "chosenAt:new Date().toISOString(),analytics:'denied'}))"
    )
    pending = [rights_row(1, "received"), rights_row(21, "in_progress", due="2099-01-01T12:00:00")]
    closed = [rights_row(9, "refused", response="Refus fictif motivé")]
    guest = {**rights_row(38, "received"), "user_id": None, "requester_email": "visitor@example.test"}

    async def api(route):
        url = urlparse(route.request.url)
        path = url.path.removeprefix("/api/v1")
        query = parse_qs(url.query)
        response_headers = {}
        if path == "/auth/me":
            data = {"id": 1, "email": "operator@example.test", "role": "admin", "is_superuser": True}
        elif path == "/privacy/admin/requests":
            assert query["limit"] == ["20"]
            status = query.get("status", ["pending"])[0]
            offset = int(query["offset"][0])
            assert offset in {0, 20}
            if query.get("case_number") == ["38"]:
                assert status == "pending" and offset == 0
                data = [guest]
            elif status == "pending":
                position = offset // 20
                data = pending[position:position + 1]
                response_headers["X-Radar-Has-More"] = "true" if position + 1 < len(pending) else "false"
            else:
                data = [row for row in closed if row["status"] == status]
        elif path == "/privacy/admin/requests/21/respond":
            body = route.request.post_data_json
            assert body == {"status": "answered", "response": "Réponse fictive validée", "reference": "TEST-21"}
            data = {**pending.pop(), **body}
            closed.append(data)
        elif path == "/privacy/admin/requests/38/respond":
            body = route.request.post_data_json
            assert body == {"status": "answered", "response": "Suite fictive tracée", "reference": "TEST-38"}
            guest.update(body)
            data = guest
        else:
            data = {}
        await route.fulfill(status=200, json=data, headers=response_headers)

    await context.route("**/api/**", api)
    page = await context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    try:
        await page.goto(BASE + "/admin/privacy-requests")
        await expect(page.get_by_text("Échéance de suivi dépassée", exact=True)).to_be_visible()
        title = await page.get_by_role("heading", level=1).bounding_box()
        root_font_size = await page.locator("html").evaluate("html => parseFloat(getComputedStyle(html).fontSize)")
        assert title and title["x"] >= root_font_size - 0.5, (title, root_font_size)
        await page.get_by_role("button", name="Page suivante").click()
        await expect(page.get_by_role("heading", name="N°21 · Accès", exact=False)).to_be_visible()
        await expect(page.get_by_text("Échéance de suivi dépassée", exact=True)).to_have_count(0)
        await page.get_by_label("Statut", exact=True).select_option("answered")
        await page.get_by_label("Réponse visible par le demandeur").fill("Réponse fictive validée")
        await page.get_by_label("Référence interne de traitement").fill("TEST-21")
        await page.get_by_role("button", name="Enregistrer la réponse").click()
        await expect(page.get_by_text("Réponse et trace opérateur enregistrées.")).to_be_visible()
        await expect(page.get_by_role("heading", name="N°21 · Accès", exact=False)).to_have_count(0)

        status_filter = page.get_by_label("Statut des demandes", exact=True)
        await status_filter.select_option("answered")
        await expect(page.get_by_text("Réponse fictive validée", exact=True)).to_be_visible()
        await expect(page.get_by_role("button", name="Enregistrer la réponse")).to_have_count(0)
        await status_filter.select_option("refused")
        await expect(page.get_by_text("Refus fictif motivé", exact=True)).to_be_visible()
        await status_filter.select_option("pending")
        await expect(page.get_by_text("Échéance de suivi dépassée", exact=True)).to_be_visible()
        await page.get_by_label("Numéro de dossier").fill("38")
        await page.get_by_role("button", name="Rechercher", exact=True).click()
        await expect(page.get_by_text("Adresse déclarée · visitor@example.test", exact=True)).to_be_visible()
        await expect(page.get_by_text("Réponse et trace opérateur enregistrées.")).to_have_count(0)
        await page.get_by_label("Statut", exact=True).select_option("answered")
        await page.get_by_label("Note interne de traitement").fill("Suite fictive tracée")
        await page.get_by_label("Référence interne de traitement").fill("TEST-38")
        await page.get_by_role("button", name="Enregistrer la trace de traitement").click()
        await expect(page.get_by_text("Suite fictive tracée", exact=True)).to_be_visible()
        await expect(page.get_by_role("button", name="Enregistrer la trace de traitement")).to_have_count(0)
        await page.get_by_role("button", name="Retour à la file").click()
        await expect(page.get_by_text("Échéance de suivi dépassée", exact=True)).to_be_visible()
        assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert not errors, errors
        print(f"PASS operator rights queue {width}px: deadlines, next page, response, terminal filters")
    finally:
        await context.close()


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            args=["--no-sandbox"], executable_path=os.environ.get("RADAR_BROWSER_PATH")
        )
        for method, width, height in [
            ("password", 1521, 722),
            ("password_setup", 390, 844),
            ("password_mfa", 1521, 722),
            ("google", 1521, 722),
            ("google_mfa", 390, 844),
        ]:
            await check_personal_rights(browser, method, {"width": width, "height": height})
        await check_public_rights(browser, 390, 844, edit_before_retry=True)
        for width, height in [(1440, 1000), (390, 844)]:
            await check_public_rights(browser, width, height)
            await check_operator_history(browser, width, height)
            context = await browser.new_context(
                viewport={"width": width, "height": height}, locale="fr-FR"
            )
            await context.add_init_script(
                "localStorage.setItem('access_token','TEST-UI-ONLY');localStorage.setItem('current_workspace_id','1');localStorage.setItem('opportunities-radar-welcome-shown-v2','true');localStorage.setItem('cookie-consent',JSON.stringify({version:'2026-11-13',chosenAt:new Date().toISOString(),analytics:'denied'}))"
            )
            bundle = {
                "id": 7,
                "version": "TEST-2026.1",
                "content_hash": "a" * 64,
                "publisher": {"name": "TEST publisher"},
                "published_at": "2026-11-13T12:00:00",
                "documents": {
                    k: ("TEST — fixture de contrat, ne pas publier. " * 5)
                    for k in [
                        "sales_terms",
                        "dpa",
                        "retention",
                        "reversibility",
                        "security",
                        "subprocessors",
                    ]
                },
            }
            proofs = []
            notes = []
            requests = []
            decided = False
            can_manage_workspace_data = False
            invoice = {
                "id": 10,
                "reference": "FAC-2026-0001",
                "title": "TEST invoice",
                "status": "SENT",
                "issue_date": "2026-11-13",
                "due_date": "2026-12-13",
                "client_id": None,
                "subtotal": 100,
                "tax_rate": 20,
                "tax_amount": 20,
                "discount_percent": 0,
                "discount_amount": 0,
                "total": 120,
                "amount_paid": 0,
                "credited_at": None,
                "items": [
                    {
                        "id": 1,
                        "description": "TEST service",
                        "quantity": 1,
                        "unit_price": 100,
                        "line_total": 100,
                        "unit": "jour",
                        "position": 0,
                    }
                ],
                "created_at": "2026-11-13T12:00:00",
                "updated_at": "2026-11-13T12:00:00",
            }

            async def api(route):
                nonlocal decided
                path = urlparse(route.request.url).path
                method = route.request.method
                if method == "POST":
                    body = route.request.post_data_json
                    requests.append((path, body))
                    if path.endswith("/legal-contracts/acceptances"):
                        proofs.append(
                            {
                                "id": 12,
                                "bundle_id": 7,
                                "plan": body["plan"],
                                "commercial_reference": body["commercial_reference"],
                                "representative": {"email": "TEST@radar.example"},
                                "accepted_at": "2026-11-13T12:00:00",
                            }
                        )
                        data = {
                            **proofs[-1],
                            "rights_activated": False,
                            "payment_confirmed": False,
                        }
                    elif path.endswith("/credit-notes"):
                        notes.append(
                            {
                                "id": 3,
                                "reference": "AVO-2026-0001",
                                "reason": body["reason"],
                                "total": "120.00",
                            }
                        )
                        invoice["credited_at"] = "2026-11-13T12:00:00"
                        data = notes[-1]
                    elif path.endswith("/decision"):
                        decided = True
                        data = {"status": "approved"}
                    elif path.endswith("/privacy/requests"):
                        data = {"id": 13}
                    elif path.endswith("/admin/publish"):
                        data = bundle
                    else:
                        raise AssertionError("Unspecified fixture mutation " + path)
                    await route.fulfill(
                        status=201,
                        content_type="application/json",
                        body=json.dumps(data),
                    )
                    return
                if path.endswith("/auth/me"):
                    data = {
                        "id": 1,
                        "email": "TEST@radar.example",
                        "full_name": "TEST operator",
                        "role": "admin",
                        "is_superuser": True,
                        "is_active": True,
                        "is_whitelisted": True,
                        "created_at": "2026-01-01T00:00:00",
                    }
                elif path.endswith("/auth/account/workspaces"):
                    data = [{
                        "id": 1,
                        "name": "TEST legal workspace",
                        "is_suspended": False,
                        "can_manage_data": can_manage_workspace_data,
                    }]
                elif path.endswith("/workspaces"):
                    data = {
                        "items": [
                            {
                                "id": 1,
                                "name": "TEST legal workspace",
                                "role": "admin",
                                "members_count": 1,
                            }
                        ]
                    }
                elif path.endswith("/subscription/current"):
                    data = {
                        "workspace_id": 1,
                        "workspace_name": "TEST legal workspace",
                        "plan": "business",
                        "plan_display_name": "Radar Business",
                        "available_features": ["invoices", "quotes", "cockpit"],
                        "enabled_packs": [],
                        "addons": [],
                        "max_seats": 3,
                        "current_seats": 1,
                    }
                elif path.endswith("/subscription/navigation"):
                    data = {"sections": {}}
                elif path.endswith("/admin/clients/orders"):
                    data = {
                        "items": (
                            []
                            if decided
                            else [
                                {
                                    "id": 4,
                                    "workspace_id": 1,
                                    "workspace_name": "TEST legal workspace",
                                    "kind": "plan",
                                    "value": "business",
                                    "status": "pending",
                                    "created_at": "2026-11-13T12:00:00",
                                }
                            ]
                        ),
                        "total": 0 if decided else 1,
                        "page": 1,
                    }
                elif path.endswith("/admin/clients/1"):
                    data = {
                        "id": 1,
                        "name": "TEST legal workspace",
                        "owner_user_id": 1,
                        "owner_name": "TEST operator",
                        "owner_email": "TEST@radar.example",
                        "owner_last_login_at": None,
                        "plan": "business",
                        "plan_display_name": "Radar Business",
                        "max_seats": 3,
                        "current_seats": 1,
                        "is_suspended": False,
                        "suspension_reason": None,
                        "suspended_at": None,
                        "pending_orders": 0 if decided else 1,
                        "created_at": "2026-11-13T12:00:00",
                        "plan_expires_at": None,
                        "company": {},
                        "owner": {
                            "user_id": 1,
                            "name": "TEST operator",
                            "email": "TEST@radar.example",
                            "must_change_password": False,
                        },
                        "members": [],
                        "invitations": [],
                        "history": [],
                        "quotes": [],
                        "external_contracts": [],
                        "subscription": {"available_features": []},
                        "orders": [
                            {
                                "id": 4,
                                "kind": "plan",
                                "value": "business",
                                "status": "approved" if decided else "pending",
                                "created_at": "2026-11-13T12:00:00",
                                "decided_at": None,
                                "authorization_reference": None,
                                "contract_acceptance_id": 12 if decided else None,
                            }
                        ],
                        "acceptances": [
                            {
                                "id": row["id"],
                                "bundle_id": row["bundle_id"],
                                "plan": row["plan"],
                                "version": bundle["version"],
                                "reference": row["commercial_reference"],
                                "accepted_at": row["accepted_at"],
                                "representative": row["representative"],
                                "content_hash": bundle["content_hash"],
                            }
                            for row in proofs
                        ],
                    }
                elif path.endswith("/subscription/admin/requests"):
                    data = (
                        []
                        if decided
                        else [
                            {
                                "id": 4,
                                "workspace_id": 1,
                                "kind": "plan",
                                "requested_value": "business",
                                "status": "pending",
                            }
                        ]
                    )
                elif (
                    "/legal-contracts/current" in path
                    or "/legal-contracts/versions/" in path
                ):
                    data = bundle
                elif path.endswith("/legal-contracts/acceptances") or path.endswith(
                    "/legal-contracts/admin/acceptances"
                ):
                    data = proofs
                elif path.endswith("/privacy/requests"):
                    data = []
                elif path.endswith("/privacy/retention-inventory"):
                    data = {
                        "datasets": [
                            {
                                "label": "Projets",
                                "count": 2,
                                "oldest_record_at": "2026-01-01T00:00:00",
                            }
                        ],
                        "automatic_erasure_enabled": False,
                    }
                elif path.endswith("/privacy/workspace-export"):
                    output = io.BytesIO()
                    with ZipFile(output, "w") as z:
                        z.writestr("manifest.json", '{"fixture":true}')
                    await route.fulfill(
                        status=200,
                        content_type="application/zip",
                        body=output.getvalue(),
                    )
                    return
                elif path.endswith("/billing/invoices/10"):
                    # Exercise an actual delayed refetch after the successful credit response.
                    if invoice["credited_at"]:
                        await asyncio.sleep(0.15)
                    data = invoice
                elif path.endswith("/billing/invoices/10/credit-notes"):
                    data = notes
                elif path.endswith("/billing/credit-notes/3/pdf"):
                    await route.fulfill(
                        status=200,
                        content_type="application/pdf",
                        body=b"%PDF-TEST-FIXTURE",
                    )
                    return
                else:
                    data = []
                await route.fulfill(
                    status=200, content_type="application/json", body=json.dumps(data)
                )

            await context.route("**/api/**", api)
            page = await context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            await page.goto(BASE + "/contracts?version=7", wait_until="networkidle")
            await page.get_by_role(
                "button", name="Télécharger cette version", exact=True
            ).wait_for()
            async with page.expect_download() as contract_download:
                await page.get_by_role(
                    "button", name="Télécharger cette version", exact=True
                ).click()
            contract_file = await contract_download.value
            assert (
                contract_file.suggested_filename == "radar-contracts-TEST-2026.1.json"
            )
            downloaded = json.loads(Path(await contract_file.path()).read_text(encoding="utf-8"))
            assert downloaded["documents"] == bundle["documents"]
            assert await page.get_by_text("TEST publisher", exact=False).count() > 0
            assert await page.evaluate(
                "document.documentElement.scrollWidth<=innerWidth"
            )
            await page.goto(BASE + "/settings/contracts", wait_until="networkidle")
            await page.get_by_label("Offre concernée", exact=True).select_option(
                "business"
            )
            await page.get_by_label(
                "Référence de l’offre ou du bon de commande", exact=True
            ).fill("TEST-OFFER-1")
            await page.get_by_role(
                "button", name="Enregistrer mon acceptation", exact=True
            ).click()
            assert not proofs
            await page.get_by_role("checkbox").check()
            await page.get_by_role(
                "button", name="Enregistrer mon acceptation", exact=True
            ).click()
            await page.get_by_text(
                "Acceptation n°12 enregistrée.", exact=False
            ).wait_for()
            assert requests[-1][1]["accepted"] is True
            assert not any(path.endswith("/decision") for path, _ in requests)
            assert await page.evaluate(
                "document.documentElement.scrollWidth<=innerWidth"
            )
            await page.goto(BASE + "/settings/privacy", wait_until="networkidle")
            await expect(page.get_by_role("heading", name="Restitution des données du workspace")).to_have_count(0)
            can_manage_workspace_data = True
            await page.reload(wait_until="networkidle")
            await page.get_by_role(
                "button", name="Consulter l’inventaire de conservation", exact=True
            ).click()
            await page.get_by_text("Projets : 2", exact=False).wait_for()
            async with page.expect_download() as export:
                await page.get_by_role(
                    "button",
                    name="Télécharger l’archive métier du workspace",
                    exact=True,
                ).click()
            assert (await export.value).suggested_filename == "radar-workspace-1.zip"
            scope = page.get_by_label("Périmètre", exact=True)
            kind = page.get_by_label("Objet", exact=True)
            await expect(kind.locator("option[value=cancellation]")).to_have_count(0)
            await scope.select_option("workspace")
            await kind.select_option("cancellation")
            await scope.select_option("personal")
            await expect(kind).to_have_value("access")
            await expect(kind.locator("option[value=cancellation]")).to_have_count(0)
            await scope.select_option("workspace")
            await kind.select_option("switching")
            async with page.expect_request("**/api/v1/privacy/requests?workspace_id=1") as workspace_request:
                await page.get_by_role("button", name="Enregistrer la demande").click()
            assert (await workspace_request.value).post_data_json == {
                "kind": "switching", "scope": "workspace", "details": "",
            }
            await expect(page.get_by_role("status").filter(has_text="Demande n°13 enregistrée")).to_be_visible()
            async with page.expect_response("**/api/v1/subscription/current"):
                await page.evaluate("localStorage.removeItem('current_workspace_id'); window.dispatchEvent(new Event('workspace-changed'))")
            await expect(page.get_by_role("heading", name="Restitution des données du workspace")).to_have_count(0)
            await page.wait_for_load_state("networkidle", timeout=10000)
            await expect(page.get_by_role("link", name="Ouvrir un espace que j’administre")).to_be_visible()
            await expect(page.get_by_role("button", name="Enregistrer la demande")).to_be_enabled()
            await page.evaluate("localStorage.setItem('current_workspace_id','1'); window.dispatchEvent(new Event('workspace-changed'))")
            assert await page.evaluate(
                "document.documentElement.scrollWidth<=innerWidth"
            )
            await page.goto(BASE + "/factures/10", wait_until="networkidle")
            await page.get_by_label("Motif de l’avoir total", exact=True).fill(
                "TEST correction intégrale validée"
            )
            await page.get_by_role("checkbox").check()
            await page.get_by_role(
                "button", name="Émettre l’avoir total", exact=True
            ).click()
            await page.get_by_text(
                "Avoir total émis. Aucun remboursement exécuté.", exact=True
            ).wait_for()
            assert notes and invoice["credited_at"]
            await expect(
                page.get_by_role("button", name="Enregistrer paiement", exact=True)
            ).to_have_count(0)
            async with page.expect_download() as credit:
                await page.get_by_role(
                    "button", name="Télécharger l’avoir PDF", exact=True
                ).click()
            assert (await credit.value).suggested_filename == "AVO-2026-0001.pdf"
            assert await page.evaluate(
                "document.documentElement.scrollWidth<=innerWidth"
            )
            await page.goto(
                BASE + "/admin/subscription-requests", wait_until="networkidle"
            )
            await page.wait_for_url("**/admin/orders")
            await page.get_by_role(
                "link", name="Ouvrir le suivi de l’entreprise", exact=True
            ).click()
            await page.get_by_role(
                "button", name="Traiter la commande", exact=True
            ).click()
            decision = page.get_by_role(
                "dialog", name="Traiter la commande", exact=True
            )
            await decision.get_by_label(
                "Preuve contractuelle", exact=True
            ).select_option("native:12")
            await decision.get_by_label(
                "Référence de l’accord ou du contrôle", exact=True
            ).fill("TEST verified agreement")
            await decision.get_by_role("checkbox").check()
            await decision.get_by_role("button", name="Confirmer", exact=True).click()
            await page.get_by_text(
                "Décision de validation enregistrée", exact=True
            ).wait_for()
            assert requests[-1][1]["contract_acceptance_id"] == 12
            assert await page.evaluate(
                "document.documentElement.scrollWidth<=innerWidth"
            )
            await page.goto(BASE + "/admin/legal", wait_until="networkidle")
            await page.get_by_label("Dossier JSON validé", exact=True).fill(
                json.dumps(
                    {
                        "version": bundle["version"],
                        "publisher": {
                            "name": "TEST publisher",
                            "legal_form": "EI",
                            "registration": "TEST RNE",
                            "siret": "12345678901234",
                            "address": "1 TEST street",
                            "email": "TEST@example.com",
                            "phone": "0123456789",
                            "publication_director": "TEST operator",
                            "hosting_name": "TEST hosting",
                            "hosting_address": "2 TEST street",
                            "hosting_contact": "hosting@example.com",
                        },
                        "documents": bundle["documents"],
                        "review_reference": "TEST review only",
                        "reviewed_for_publication": True,
                    }
                )
            )
            await page.get_by_role(
                "button", name="Publier cette version validée", exact=True
            ).click()
            await page.get_by_text(
                "Version TEST-2026.1 publiée", exact=False
            ).wait_for()
            assert await page.evaluate(
                "document.documentElement.scrollWidth<=innerWidth"
            )
            assert not errors, errors
            await page.screenshot(
                path=f"/tmp/radar-legal-workflows-{width}.png", full_page=True
            )
            print(
                f"PASS {width}px: published texts, explicit acceptance, archive, retention inventory, credit, audited approval, operator publication (API fixtures)",
                flush=True,
            )
            await context.close()
        await browser.close()


asyncio.run(main())
