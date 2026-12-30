"""Explicit local fixtures for search, templates, integration states and external review."""

import asyncio, json, os, re
from datetime import date
from pathlib import Path
from tempfile import gettempdir
from urllib.parse import urlparse, parse_qs
from playwright.async_api import async_playwright, expect

BASE = os.environ.get("RADAR_UI_BASE_URL", "http://127.0.0.1:3000")
if urlparse(BASE).hostname not in {"localhost", "127.0.0.1"}:
    raise RuntimeError("Local fixtures only")
OUT = Path(gettempdir()) / "radar-workflows-ui"
OUT.mkdir(exist_ok=True)
USER = {
    "id": 7,
    "full_name": "TEST Owner",
    "email": "owner@example.com",
    "role": "pm",
    "is_active": True,
    "is_whitelisted": True,
    "is_superuser": False,
}
LONG_BILLING_LINE = "Captation-" + "detail" * 12
LEGACY_PAYMENT_TERMS = "Chèque à réception de la facture"
CUSTOM_PAYMENT_TERMS = "Virement en deux échéances"


async def check_billing_editor(page, width):
    await page.set_viewport_size({"width": width, "height": 722})
    for path, table_name in (("devis", "Lignes du devis"), ("factures", "Lignes de la facture")):
        await page.goto(f"{BASE}/{path}/31", wait_until="domcontentloaded")
        if path == "devis":
            sign = page.get_by_role("link", name="Faire signer", exact=True)
            await expect(sign).to_be_visible()
            assert await sign.evaluate("link => link.nextElementSibling?.textContent.trim()") == "Marquer envoyé"
            if width >= 640:
                sign_box = await sign.bounding_box()
                sent_box = await page.get_by_role("button", name="Marquer envoyé", exact=True).bounding_box()
                assert sign_box["x"] + sign_box["width"] <= sent_box["x"]
        await page.get_by_role("button", name="Modifier", exact=True).click()
        if path == "factures":
            method = page.get_by_role("combobox", name="Conditions de règlement", exact=True)
            details = page.get_by_role("textbox", name="Préciser les conditions de règlement", exact=True)
            await expect(method).to_have_text("Autre")
            await expect(details).to_have_value(LEGACY_PAYMENT_TERMS)
            for label in ("Mandat de prélèvement", "Virement", "Paiement en ligne"):
                await method.click()
                await page.get_by_role("option", name=label, exact=True).click()
                await expect(method).to_have_text(label)
                await expect(details).to_have_count(0)
            await method.click()
            await page.get_by_role("option", name="Autre", exact=True).click()
            await expect(details).to_have_value(LEGACY_PAYMENT_TERMS)
            await details.fill(CUSTOM_PAYMENT_TERMS)
        table = page.get_by_role("table", name=table_name)
        line = table.get_by_role("row").filter(has_text=LONG_BILLING_LINE)
        await line.scroll_into_view_if_needed()
        assert await table.evaluate("el => el.parentElement.scrollWidth <= el.parentElement.clientWidth")
        assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        price_column = table.get_by_role("columnheader", name="Prix unit.", exact=True)
        if width < 640:
            await expect(price_column).to_have_count(0)
            await expect(line.get_by_text("2 heures ×", exact=False)).to_be_visible()
        else:
            await expect(price_column).to_be_visible()

        await line.get_by_role("button", name="Modifier la ligne", exact=True).click()
        dialog = page.get_by_role("dialog", name="Modifier la ligne")
        await dialog.get_by_placeholder("Description de la prestation").fill("Captation et montage")
        await dialog.get_by_role("button", name="Enregistrer", exact=True).click()
        await expect(dialog).to_be_hidden()
        edited = table.get_by_role("row").filter(has_text="Captation et montage")
        await edited.scroll_into_view_if_needed()
        actions = page.get_by_role("group", name="Enregistrement du document")
        await expect(actions).to_be_in_viewport()
        if width < 1024:
            navigation = page.get_by_role("navigation", name="Accès rapides")
            await expect(navigation).to_be_in_viewport()
            actions_box, navigation_box = await actions.bounding_box(), await navigation.bounding_box()
            assert actions_box["y"] + actions_box["height"] <= navigation_box["y"]
            await navigation.get_by_role("link", name="Vue d’ensemble").click(trial=True)
            if os.environ.get("RADAR_TEST_ANALYTICS_ID"):
                await navigation.get_by_role("button", name="Préférences cookies").click(trial=True)
        await actions.get_by_role("button", name="Enregistrer", exact=True).click()
        await expect(actions).to_have_count(0)
        await page.reload(wait_until="domcontentloaded")
        await expect(edited).to_be_visible()
        if path == "factures":
            await expect(page.get_by_text(CUSTOM_PAYMENT_TERMS, exact=True)).to_be_visible()
            await page.get_by_role("link", name="Informations de l’émetteur", exact=True).click()
            await expect(page.get_by_role("tab", name="Facturation", exact=True)).to_have_attribute("aria-selected", "true")
            await page.get_by_label("Raison sociale", exact=True).fill("TEST Émetteur")
            await page.get_by_label("SIRET", exact=True).fill("123 456 789 01234")
            await page.get_by_role("button", name="Enregistrer", exact=True).click()
            await expect(page.get_by_role("status").filter(has_text="Informations enregistrées")).to_be_visible()
            await page.reload(wait_until="domcontentloaded")
            await expect(page.get_by_label("Raison sociale", exact=True)).to_have_value("TEST Émetteur")
            await expect(page.get_by_label("SIRET", exact=True)).to_have_value("123 456 789 01234")
        if width == 390 and path == "devis":
            await page.get_by_role("link", name="Faire signer", exact=True).click()
            await page.wait_for_url("**/devis/31/signature")
            await expect(page.get_by_role("dialog")).to_have_count(0)
            signing = page.get_by_role("main")
            progression = signing.get_by_role("progressbar", name="Progression de la signature")
            await expect(progression).to_have_attribute("aria-valuenow", "1")
            await expect(signing.get_by_role("link", name="Ouvrir le PDF complet")).to_have_attribute("href", re.compile("^blob:"))
            await signing.get_by_role("button", name="Continuer", exact=True).click()
            await expect(progression).to_have_attribute("aria-valuenow", "2")
            await signing.get_by_label("Nom et prénom du signataire").fill("Camille de Recette")
            await signing.get_by_role("checkbox").check()
            await signing.get_by_role("button", name="Continuer", exact=True).click()
            await expect(progression).to_have_attribute("aria-valuenow", "3")
            confirm = signing.get_by_role("button", name="Enregistrer la signature", exact=True)
            await expect(confirm).to_be_disabled()
            pad = signing.locator("canvas")
            await pad.scroll_into_view_if_needed()
            area = await pad.bounding_box()
            assert area
            await page.mouse.move(area["x"] + 20, area["y"] + 35)
            await page.mouse.down()
            await page.mouse.move(area["x"] + 85, area["y"] + 18, steps=6)
            await page.mouse.up()
            await confirm.click()
            await expect(signing.get_by_role("heading", name="Devis signé.")).to_be_visible()
            await expect(page.get_by_role("button", name="Télécharger l’exemplaire signé")).to_be_visible()
    await page.set_viewport_size({"width": width, "height": 960})


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            executable_path=os.environ.get("RADAR_BROWSER_PATH"), args=["--no-sandbox"]
        )
        for width in [1440, 390, 320]:
            context = await browser.new_context(
                viewport={"width": width, "height": 960}, locale="fr-FR"
            )
            await context.add_init_script(
                "if (window === window.top) {"
                "localStorage.setItem('access_token','TEST-workflows');"
                "localStorage.setItem('current_workspace_id','1');"
                "localStorage.setItem('opportunities-radar-welcome-shown-v2','true');"
                "localStorage.setItem('cookie-consent',JSON.stringify({version:'2026-11-13',chosenAt:new Date().toISOString(),analytics:'denied'}));"
                "}"
            )
            templates = []
            errors = []
            made = []
            project_deliverables = []
            project_writes = []
            production_writes = []
            inbox_writes = []
            calendar_events = []
            calendar_authorization = True
            disconnect_attempts = 0
            calendar_month = date.today().strftime("%Y-%m")
            google_events_available = False
            second_deadline_page_available = False
            deadline_pages = []
            fail = True
            can_write = True
            workspace_fixture = {"id": 1, "name": "TEST Workspace", "owner_user_id": USER["id"], "members": []}
            billing_documents = {
                kind: {
                    "id": 31,
                    "title": "Captation pour le concert de recette",
                    "reference": reference,
                    "status": "DRAFT",
                    "issue_date": "2026-11-27",
                    "created_at": "2026-11-27T09:00:00",
                    "updated_at": "2026-11-27T09:00:00",
                    "subtotal": "180.00",
                    "tax_rate": "20",
                    "tax_amount": "36.00",
                    "discount_percent": "0",
                    "discount_amount": "0",
                    "total": "216.00",
                    "amount_paid": "0",
                    "terms": LEGACY_PAYMENT_TERMS if kind == "invoices" else None,
                    "onsite_signature_enabled": kind == "quotes",
                    "items": [{
                        "id": 15, "position": 0, "description": LONG_BILLING_LINE, "quantity": "2.00",
                        "unit": "heures", "unit_price": "90.00", "line_total": "180.00",
                    }],
                }
                for kind, reference in (
                    ("quotes", "DEV-2026-001"),
                    ("invoices", "BROUILLON-12345678901234567890123456789012"),
                )
            }
            crm_client = {
                "id": 5,
                "name": "TEST Client CRM",
                "contacts": [
                    {"name": "Contact principal"},
                    {"name": None, "email": "second-contact@example.com", "phone": "+33123456789"},
                ],
            }

            async def api(route):
                nonlocal fail, calendar_authorization, disconnect_attempts
                url = urlparse(route.request.url)
                path = url.path
                status = 200
                if path.endswith("/auth/me"):
                    data = USER
                elif path.endswith("/subscription/current"):
                    data = {
                        "workspace_id": 1,
                        "workspace_name": "TEST Workspace",
                        "can_write": can_write,
                        "plan": "business",
                        "plan_display_name": "Radar Business",
                        "available_features": [
                            "cockpit",
                            "projects",
                            "production",
                            "calendar",
                            "leads",
                            "events",
                            "discovery",
                            "assets",
                            "clients",
                            "quotes",
                            "invoices",
                        ],
                        "max_seats": 10,
                        "current_seats": 1,
                    }
                elif path.endswith("/subscription/navigation"):
                    data = {
                        "sections": {
                            "Organisation": [
                                {
                                    "path": "/today",
                                    "label": "Vue d’ensemble",
                                    "icon": "LayoutDashboard",
                                    "available": True,
                                    "locked": False,
                                    "admin_only": False,
                                },
                                {
                                    "path": "/templates",
                                    "label": "Modèles de production",
                                    "icon": "FolderOpen",
                                    "available": True,
                                    "locked": False,
                                    "admin_only": False,
                                }
                            ]
                        }
                    }
                elif path in {"/api/v1/billing/quotes/31", "/api/v1/billing/invoices/31"}:
                    document = billing_documents[path.split("/")[-2]]
                    if route.request.method == "PATCH":
                        assert parse_qs(url.query) == {"workspace_id": ["1"]}
                        payload = route.request.post_data_json
                        assert payload["expected_updated_at"] == document["updated_at"]
                        assert payload["items"][0]["id"] == 15
                        assert payload["items"][0]["description"] == "Captation et montage"
                        if path.endswith("/invoices/31"):
                            assert payload["terms"] == CUSTOM_PAYMENT_TERMS
                            document["terms"] = payload["terms"]
                        document["items"][0].update(payload["items"][0])
                        document["updated_at"] = "2026-11-27T10:00:00"
                    data = document
                elif path == "/api/v1/billing/quotes/31/onsite-signature/preview":
                    data = {
                        "reference": "DEV-2026-001",
                        "pdf_base64": "JVBERi0xLjQKJSVFT0YK",
                        "document_sha256": "a" * 64,
                        "document_version": billing_documents["quotes"]["updated_at"],
                        "attestation": "Je déclare avoir lu ce devis et j’accepte son contenu et ses conditions.",
                    }
                elif path == "/api/v1/billing/quotes/31/onsite-signature":
                    payload = route.request.post_data_json
                    assert route.request.method == "POST"
                    assert parse_qs(url.query) == {"workspace_id": ["1"]}
                    assert payload["signer_name"] == "Camille de Recette" and payload["consent"] is True
                    assert payload["document_sha256"] == "a" * 64
                    assert payload["document_version"] == billing_documents["quotes"]["updated_at"]
                    assert payload["signature_png"].startswith("iVBOR")
                    signed_at = "2026-11-27T11:00:00Z"
                    billing_documents["quotes"].update(status="ACCEPTED", onsite_signed_at=signed_at)
                    data, status = {"signed_at": signed_at}, 201
                elif path.endswith("/workbench/templates"):
                    assert parse_qs(url.query).get("workspace_id") == ["1"]
                    if route.request.method == "POST":
                        body = route.request.post_data_json
                        assert body["definition"]["tasks"] == [
                            {"title": "Brief", "day": -2}
                        ]
                        templates.append({"id": 1, **body})
                        data = templates[0]
                        status = 201
                    elif fail:
                        status = 503
                        data = {"detail": "TEST indisponible"}
                    else:
                        data = templates
                elif path.endswith("/workbench/templates/1/instantiate"):
                    made.append(route.request.post_data_json)
                    data = {"url": "/events/42", "event_id": 42, "project_id": 12}
                    status = 201
                elif path == "/api/v1/events/42":
                    assert parse_qs(url.query).get("workspace_id") == ["1"]
                    data = {
                        "event": {
                            "id": 42, "project_id": 12, "name": "TEST Concert programmé",
                            "venue": "Salle de recette", "starts_at": "2026-11-20T12:00:00",
                            "ends_at": "2026-11-20T23:00:00", "forecast_budget": "1420.50",
                        },
                        "artists": [{"id": "test-artist", "name": "TEST Artiste programmé"}],
                    }
                elif path.endswith("/workbench/search"):
                    assert parse_qs(url.query).get("workspace_id") == ["1"]
                    data = [
                        {
                            "id": "12",
                            "kind": "project",
                            "name": "TEST Production",
                            "url": "/projects/12",
                        }
                    ]
                elif path == "/api/v1/agency/clients/search":
                    assert parse_qs(url.query) == {"workspace_id": ["1"]}
                    assert route.request.method == "POST"
                    search = route.request.post_data_json
                    if search["skip"] == 24 or search["search"] == "Client page 2":
                        data = {"items": [{"id": 6, "name": "TEST Client page 2", "contacts": []}], "has_more": False}
                    else:
                        data = {"items": [crm_client], "has_more": not search["search"]}
                elif path == "/api/v1/agency/clients/summary":
                    assert parse_qs(url.query) == {"workspace_id": ["1"]}
                    data = {"client_count": 25, "active_projects_count": 0, "active_deals_count": 0, "total_value": 1250}
                elif path == "/api/v1/agency/clients/5":
                    assert parse_qs(url.query).get("workspace_id") == ["1"]
                    assert route.request.method == "GET"
                    data = {**crm_client, "country": "Belgique", "notes": "Notes de recette"}
                elif path == "/api/v1/agency/projects/12/detail":
                    data = {
                        "id": 12,
                        "name": "TEST Production",
                        "client_name": "TEST Client",
                        "status": "active",
                        "days_until_deadline": None,
                        "deliverables_total": len(project_deliverables),
                        "deliverables_approved": 0,
                        "progress_percent": 0,
                        "pending_validations": 0,
                        "tasks_todo": 0,
                        "tasks_doing": 0,
                        "tasks_done": 0,
                    }
                elif path in {"/api/v1/agency/projects/search", "/api/v1/agency/projects/12"}:
                    project = {
                        "id": 12, "name": "TEST Production", "client_id": 5,
                        "client_name": "TEST Client", "status": "active",
                        "is_urgent": False, "progress_percent": 0,
                        "deliverables_count": len(project_deliverables),
                        "deliverables_approved": 0,
                    }
                    if path.endswith("/search"):
                        assert route.request.method == "POST"
                        assert parse_qs(url.query).get("workspace_id") == ["1"]
                        term = route.request.post_data_json["search"]
                        if term == "Projet historique":
                            data = {
                                "items": [{**project, "id": 119, "name": "TEST Projet historique"}],
                                "total": 1,
                            }
                        elif term:
                            data = {"items": [], "total": 0}
                        else:
                            data = {"items": [project], "total": 1}
                    else:
                        data = project
                elif path == "/api/v1/agency/projects":
                    if route.request.method == "POST":
                        project_writes.append(route.request.post_data_json)
                        data = {"id": 13, **project_writes[-1]}
                    else:
                        data = []
                elif path == "/api/v1/agency/projects/12/overview":
                    data = {"today_tasks": [], "pending_validations": [], "recent_activity": []}
                elif path == "/api/v1/agency/projects/12/deliverables":
                    assert parse_qs(url.query).get("workspace_id") == ["1"]
                    if route.request.method == "POST":
                        data = {"id": 21, "status": "draft", **route.request.post_data_json}
                        project_deliverables.append(data)
                    else:
                        data = project_deliverables
                elif path == "/api/v1/agency/deliverables" and route.request.method == "POST":
                    assert parse_qs(url.query).get("workspace_id") == ["1"]
                    production_writes.append(route.request.post_data_json)
                    data = {"id": 23, "status": "draft", **production_writes[-1]}
                elif path == "/api/v1/inbox":
                    assert parse_qs(url.query).get("workspace_id") == ["1"]
                    if route.request.method == "POST":
                        inbox_writes.append(route.request.post_data_json)
                        data = {"id": 24}
                    else:
                        data = {"items": [], "inbox_count": 0, "triaged_count": 0, "done_count": 0}
                elif path == "/api/v1/agency/calendar":
                    assert parse_qs(url.query).get("workspace_id") == ["1"]
                    if route.request.method == "POST":
                        data = {"id": 25, "project_name": "TEST Projet historique", **route.request.post_data_json}
                        calendar_events.append(data)
                    else:
                        data = calendar_events
                elif path == "/api/v1/agency/production":
                    selected_project = parse_qs(url.query).get("project_id")
                    production_items = list(project_deliverables)
                    if not selected_project:
                        production_items.append({
                            "id": 22, "name": "TEST Autre production", "status": "draft",
                            "project_id": 13, "project_name": "TEST Autre projet",
                        })
                    else:
                        assert selected_project == ["12"]
                    data = {
                        "columns": [{
                            "status": "draft",
                            "label": "Brouillon",
                            "count": len(production_items),
                            "items": production_items,
                        }],
                        "total_items": len(production_items),
                    }
                elif path == "/api/v1/workbench/projects/12/connections":
                    data = {"event_id": 42, "client_id": None, "client_url": None}
                elif path == "/api/v1/workbench/projects/12/reviewable-deliverables":
                    assert parse_qs(url.query).get("workspace_id") == ["1"]
                    data = [
                        {"id": item["id"], "name": item["name"], "has_link": bool(item["link"])}
                        for item in project_deliverables
                    ]
                elif path.endswith("/integrations/status"):
                    data = {
                        "checked_at": "2026-11-20T12:00:00",
                        "notice": "Configuration seule : aucun succès fournisseur présumé.",
                        "providers": [
                            {
                                "id": "spotify",
                                "name": "Spotify",
                                "state": "configured_unverified",
                                "scope": "plateforme",
                            },
                            {
                                "id": "drive",
                                "name": "Google Drive",
                                "state": "not_configured",
                                "scope": "mon compte",
                                "configured": False,
                                "authorization_stored": False,
                            },
                            {
                                "id": "calendar",
                                "name": "Google Calendar",
                                "state": "authorization_expired" if calendar_authorization else "not_connected",
                                "scope": "mon compte",
                                "configured": True,
                                "authorization_stored": calendar_authorization,
                            },
                        ],
                        "observations": [],
                        "jobs": [],
                    }
                elif path == "/api/v1/workspaces/1":
                    if route.request.method == "PATCH":
                        assert parse_qs(url.query) == {"workspace_id": ["1"]}
                        payload = route.request.post_data_json
                        assert payload["legal_name"] == "TEST Émetteur"
                        assert payload["siret"] == "123 456 789 01234"
                        assert "name" not in payload
                        workspace_fixture.update(payload)
                    data = workspace_fixture
                elif path == "/api/v1/calendar/google/disconnect":
                    assert route.request.method == "DELETE"
                    disconnect_attempts += 1
                    if disconnect_attempts == 1:
                        status, data = 503, {"detail": "Stockage des autorisations indisponible"}
                    else:
                        calendar_authorization = False
                        data = {"success": True}
                elif path == "/api/v1/calendar/google/init":
                    assert parse_qs(url.query).get("workspace_id") == ["1"]
                    status, data = 503, {"detail": "Connexion indisponible"}
                elif path == "/api/v1/calendar/google/status":
                    data = {"connected": True}
                elif path == "/api/v1/calendar/google/events":
                    if google_events_available:
                        bounds = parse_qs(url.query)
                        assert bounds["start_at"][0].endswith("Z") and bounds["end_before"][0].endswith("Z")
                        data = [{
                            "id": "test-span", "summary": "TEST Atelier Google",
                            "start": f"{calendar_month}-08", "end": f"{calendar_month}-10", "all_day": True,
                        }]
                    else:
                        status, data = 403, {"detail": "Accès Google refusé"}
                elif path == "/api/v1/opportunities" and "deadline_after" in parse_qs(url.query):
                    query = parse_qs(url.query)
                    assert query["workspace_id"] == ["1"]
                    assert query["size"] == ["100"] and query["sort_by"] == ["deadline_at"]
                    current_page = int(query["page"][0])
                    deadline_pages.append(current_page)
                    if current_page == 2 and not second_deadline_page_available:
                        status, data = 503, {"detail": "Page indisponible"}
                    else:
                        day = "09" if current_page == 1 else "10"
                        data = {
                            "total": 101, "pages": 2, "page": current_page, "size": 100,
                            "items": [{
                                "id": current_page, "title": f"TEST Échéance page {current_page}",
                                "deadline_at": f"{calendar_month}-{day}T08:30:00",
                                "organization": "TEST Organisme", "budget_amount": None,
                                "budget_currency": "EUR", "score": 5,
                            }],
                        }
                elif path.endswith("/review/resolve"):
                    data = {
                        "name": "TEST Film",
                        "link": "https://example.com/film",
                        "status": "pending",
                        "expires_at": "2026-11-27T12:00:00",
                    }
                elif path.endswith("/review/decide"):
                    assert (
                        route.request.post_data_json["feedback"] == "Changer le titre"
                    )
                    data = {"status": "changes"}
                else:
                    data = []
                await route.fulfill(
                    status=status,
                    content_type="application/json",
                    body=json.dumps(data),
                )

            await context.route("**/api/**", api)
            page = await context.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            await page.goto(BASE + "/templates", wait_until="networkidle")
            fail = False
            await page.get_by_role("button", name="Réessayer", exact=True).click()
            await page.get_by_label("Nom du modèle", exact=True).fill("TEST Concert")
            await page.get_by_label("Usage", exact=True).select_option("event")
            await page.get_by_label("Tâches · une par ligne").fill("Brief | -2")
            await page.get_by_role("button", name="Enregistrer le modèle").click()
            await page.get_by_role("button", name="Utiliser ce modèle").click()
            await page.get_by_label("Démarrage · UTC", exact=True).fill(
                "2026-11-20T12:00"
            )
            await page.get_by_label("Fin · UTC", exact=True).fill("2026-11-20T23:00")
            await page.screenshot(
                path=str(OUT / f"templates-{width}.png"), full_page=True
            )
            await page.get_by_role("button", name="Créer la production").click()
            await page.wait_for_url("**/events/42")
            assert made[-1]["starts_at"] == "2026-11-20T12:00:00"
            await expect(page.get_by_role("heading", name="TEST Concert programmé", exact=True)).to_be_visible()
            await expect(page.get_by_role("link", name="TEST Artiste programmé", exact=True)).to_have_attribute("href", "/discovery/test-artist")
            await expect(page.get_by_role("link", name="Production, documents et tâches", exact=True)).to_have_attribute("href", "/projects/12")
            assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            if os.environ.get("RADAR_TEST_ANALYTICS_ID"):
                name = "Préférences cookies"
                navigation = (
                    page.get_by_role("navigation", name="Accès rapides")
                    if width < 1024 else page.get_by_role("banner")
                )
                preferences = navigation.get_by_role("button", name=name, exact=True)
                await expect(page.get_by_role("button", name=name, exact=True)).to_have_count(1)
                await preferences.click()
                await expect(preferences).to_have_attribute("aria-expanded", "true")
                choices = page.get_by_role("complementary", name="Choix des cookies")
                await expect(choices).to_be_focused()
                await choices.get_by_role("button", name="Tout refuser", exact=True).click()
                await expect(preferences).to_be_focused()
                await expect(preferences).to_have_attribute("aria-expanded", "false")
            await page.goto(BASE + "/integrations", wait_until="networkidle")
            await expect(
                page.get_by_text("Configuré · disponibilité à vérifier", exact=True)
            ).to_be_visible()
            await expect(
                page.get_by_text(
                    "Autorisation expirée · reconnexion possible", exact=True
                )
            ).to_be_visible()
            await page.get_by_role("link", name="Gérer Google Drive", exact=True).click()
            await expect(page.get_by_role("tab", name="Google Drive", exact=True)).to_have_attribute("aria-selected", "true")
            await expect(page.get_by_text("Configuration requise sur le serveur", exact=True)).to_be_visible()
            await expect(page.get_by_role("button", name="Connecter Google Drive", exact=True)).to_have_count(0)
            await page.goto(BASE + "/workspace/settings?tab=calendar&calendar_error=access_denied", wait_until="domcontentloaded")
            await expect(page.get_by_role("tab", name="Google Calendar", exact=True)).to_have_attribute("aria-selected", "true")
            await expect(page.get_by_text("Vous avez refusé l’autorisation dans Google.", exact=True)).to_be_visible()
            assert "calendar_error" not in page.url
            await page.screenshot(path=str(OUT / f"google-calendar-settings-{width}.png"), full_page=True)
            disconnect = page.get_by_role("button", name="Déconnecter de Radar", exact=True)
            await disconnect.click()
            await expect(page.get_by_text("Impossible de retirer l’autorisation Google Calendar de Radar. Réessayez.", exact=True)).to_be_visible()
            await expect(disconnect).to_be_enabled()
            await disconnect.click()
            await expect(page.get_by_text("Aucune autorisation enregistrée", exact=True)).to_be_visible()
            await expect(disconnect).to_have_count(0)
            await page.get_by_role("button", name="Connecter Google Calendar", exact=True).click()
            await expect(page.get_by_text("Impossible de démarrer la connexion à Google Calendar. Réessayez.", exact=True)).to_be_visible()
            await page.goto(BASE + "/leads/calendar", wait_until="domcontentloaded")
            await page.get_by_role("link", name="Vérifier la connexion Google Calendar", exact=True).click()
            await expect(page.get_by_role("tab", name="Google Calendar", exact=True)).to_have_attribute("aria-selected", "true")
            google_events_available = True
            await page.goto(BASE + "/leads/calendar", wait_until="domcontentloaded")
            await expect(page.get_by_text("Impossible de charger les échéances Radar de cette période.")).to_be_visible()
            second_deadline_page_available = True
            await page.get_by_role("button", name="Réessayer", exact=True).click()
            day_nine = page.get_by_role("button", name=re.compile(r"\b9 .*?, 2 éléments$"))
            await day_nine.click()
            deadline_detail = page.get_by_role("dialog", name=re.compile("Événements du"))
            await expect(deadline_detail.get_by_text("TEST Atelier Google", exact=True)).to_be_visible()
            await expect(deadline_detail.get_by_role("link", name="TEST Échéance page 1", exact=True)).to_be_visible()
            await page.keyboard.press("Escape")
            await expect(day_nine).to_be_focused()
            await page.get_by_role("button", name=re.compile(r"\b10 .*?, 1 élément$")).click()
            await expect(deadline_detail.get_by_role("link", name="TEST Échéance page 2", exact=True)).to_be_visible()
            await expect(deadline_detail.get_by_text("TEST Atelier Google", exact=True)).to_have_count(0)
            assert deadline_pages[-2:] == [1, 2]
            assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            await page.keyboard.press("Escape")
            await page.goto(BASE + "/integrations", wait_until="domcontentloaded")
            await page.get_by_role(
                "button", name="Rechercher dans cet espace", exact=True
            ).click()
            await page.get_by_label("Votre recherche", exact=True).fill("Production")
            await page.get_by_role("button", name="Rechercher", exact=True).click()
            await expect(
                page.get_by_role("link", name="Projet TEST Production", exact=False)
            ).to_be_visible()
            await page.keyboard.press("Escape")
            assert await page.evaluate(
                "document.documentElement.scrollWidth <= innerWidth"
            ), f"Overflow at {width}"
            async with page.expect_response(
                lambda response: urlparse(response.url).path == "/api/v1/workbench/projects/12/reviewable-deliverables"
            ):
                await page.goto(BASE + "/projects/12", wait_until="domcontentloaded")
            choices = page.get_by_label("Livrable à faire valider", exact=True)
            await expect(choices.get_by_role("option")).to_have_count(1)
            await page.get_by_role("button", name="Livrable", exact=True).click()
            dialog = page.get_by_role("dialog", name="Nouveau livrable")
            name = "TEST Affiche finale"
            await dialog.get_by_placeholder("Ex: Vidéo teaser", exact=True).fill(name)
            await dialog.get_by_placeholder("https://...", exact=True).fill("https://example.com/affiche")
            await dialog.get_by_role("button", name="Créer", exact=True).click()
            await expect(dialog).to_be_hidden()
            await choices.select_option(label=name)
            await expect(page.get_by_role("button", name="Créer un lien de validation")).to_be_enabled()
            await page.get_by_role("tab", name="Livrables", exact=True).click()
            actions = page.get_by_role("button", name=f"Actions pour {name}", exact=True)
            await expect(actions).to_be_visible()
            assert await actions.evaluate(
                "button => button.getBoundingClientRect().right <= innerWidth"
            )
            await actions.click(trial=True)

            await page.goto(BASE + "/clients", wait_until="domcontentloaded")
            await page.get_by_role("button", name="Actions pour TEST Client CRM").click()
            await page.get_by_role("menuitem", name="Modifier", exact=True).click()
            editor = page.get_by_role("dialog", name="Modifier le client")
            await expect(editor.get_by_label("Pays", exact=True)).to_have_value("Belgique")
            await expect(editor.get_by_label("Notes internes", exact=True)).to_have_value("Notes de recette")
            await editor.get_by_role("button", name="Annuler", exact=True).click()
            await page.get_by_role("button", name="Page suivante", exact=True).click()
            await expect(page.get_by_role("heading", name="TEST Client page 2", exact=True)).to_be_visible()
            await expect(page.get_by_text("25", exact=True)).to_be_visible()
            await expect(page.get_by_role("button", name="Page suivante", exact=True)).to_be_disabled()

            await page.goto(BASE + "/projects", wait_until="domcontentloaded")
            await page.get_by_role("button", name="Nouveau projet", exact=True).click()
            await page.get_by_placeholder("Ex: Campagne Summer 2025").fill("TEST nouveau projet")
            picker_search = page.get_by_role("searchbox", name="Rechercher un client", exact=True)
            await picker_search.fill("Client page 2")
            client_picker = page.get_by_label("Client (facultatif)", exact=True)
            await expect(client_picker.get_by_role("option", name="TEST Client page 2")).to_have_count(1)
            await picker_search.press("Enter")
            await client_picker.select_option("6")
            await page.get_by_role("button", name="Créer le projet", exact=True).click()
            await expect(page.get_by_text("Projet créé", exact=True)).to_be_visible()
            assert [request["client_id"] for request in project_writes] == [6]

            await page.goto(BASE + "/production", wait_until="domcontentloaded")
            await page.get_by_role("button", name="Nouveau livrable", exact=True).click()
            creation = page.get_by_role("dialog", name="Nouveau livrable")
            await creation.get_by_label("Nom *", exact=True).fill("TEST Livrable historique")
            project_search = creation.get_by_role("searchbox", name="Rechercher un projet", exact=True)
            await project_search.fill("Projet historique")
            project_select = creation.get_by_label("Projet *", exact=True)
            await expect(project_select.get_by_role("option", name="TEST Projet historique", exact=False)).to_have_count(1)
            await project_search.press("Enter")
            await project_select.select_option("119")
            await project_search.fill("Sans correspondance")
            await expect(creation.get_by_text("Aucun projet trouvé.", exact=True)).to_be_visible()
            await expect(project_select).to_have_value("119")
            await creation.get_by_role("button", name="Créer le livrable", exact=True).click()
            await expect(creation).to_be_hidden()
            assert [request["project_id"] for request in production_writes] == [119]

            await page.goto(BASE + "/inbox", wait_until="domcontentloaded")
            capture = page.get_by_placeholder("Capturer une idée...", exact=False)
            await capture.fill("Préparer #Projet historique")
            await page.get_by_role("button", name="#TEST Projet historique", exact=True).click()
            await expect(capture).to_have_value('Préparer #"TEST Projet historique" ')
            await page.get_by_role("button", name="Capturer", exact=True).click()
            await expect(page.get_by_text("Capturé !", exact=True)).to_be_visible()
            assert [request["text"] for request in inbox_writes] == ['Préparer #"TEST Projet historique" ']
            assert len(project_writes) == 1

            await page.goto(BASE + "/agency-calendar", wait_until="domcontentloaded")
            add_event = page.get_by_role("button", name="Nouvel événement", exact=True)
            await add_event.click()
            event_form = page.get_by_role("dialog", name="Nouvel événement")
            await event_form.get_by_label("Titre *", exact=True).fill("TEST Réunion agenda")
            calendar_search = event_form.get_by_role("searchbox", name="Rechercher un projet", exact=True)
            await calendar_search.fill("Projet historique")
            agenda_project = event_form.get_by_label("Projet (facultatif)", exact=True)
            await expect(agenda_project.get_by_role("option", name="TEST Projet historique", exact=False)).to_have_count(1)
            await agenda_project.select_option("119")
            await event_form.get_by_role("button", name="Créer l'événement", exact=True).click()
            await expect(event_form).to_be_hidden()
            await expect(add_event).to_be_focused()
            await expect(page.get_by_role("heading", name="TEST Réunion agenda", exact=True)).to_be_visible()
            assert [event["project_id"] for event in calendar_events] == [119]

            await check_billing_editor(page, width)

            can_write = False
            await page.goto(BASE + "/agency-calendar", wait_until="domcontentloaded")
            await expect(page.get_by_role("heading", name="TEST Réunion agenda", exact=True)).to_be_visible()
            await expect(add_event).to_have_count(0)
            await expect(page.get_by_role("button", name="Ajouter un événement", exact=True)).to_have_count(0)
            await expect(page.get_by_role("button", name="Supprimer TEST Réunion agenda", exact=True)).to_have_count(0)
            await page.goto(BASE + "/projects/12", wait_until="domcontentloaded")
            await expect(page.get_by_text("Lecture seule", exact=True)).to_be_visible()
            await expect(page.get_by_role("button", name="Livrable", exact=True)).to_have_count(0)
            await expect(page.get_by_role("button", name="Créer un lien de validation")).to_have_count(0)
            await page.get_by_label("Livrable", exact=True).select_option(label=name)
            await expect(page.get_by_role("button", name="Actualiser les validations")).to_be_visible()
            await page.get_by_role("tab", name="Livrables", exact=True).click()
            await expect(page.get_by_role("link", name="Ouvrir", exact=True)).to_have_attribute(
                "href", "https://example.com/affiche"
            )
            await expect(actions).to_have_count(0)

            await page.goto(BASE + "/projects", wait_until="domcontentloaded")
            await page.get_by_role("link", name="Production de TEST Production", exact=True).click()
            await page.wait_for_url("**/production?project_id=12")
            await expect(page.get_by_text(name, exact=True)).to_be_visible()
            await expect(page.get_by_text("TEST Autre production", exact=True)).to_have_count(0)
            await page.get_by_role("link", name="Voir toute la production", exact=True).click()
            await expect(page.get_by_text("TEST Autre production", exact=True)).to_be_visible()
            await expect(page.get_by_role("button", name="Nouveau livrable", exact=True)).to_have_count(0)
            await expect(page.get_by_role("button", name="Demander validation", exact=True)).to_have_count(0)
            await expect(page.locator('[draggable="true"]')).to_have_count(0)
            await actions.click()
            await expect(page.get_by_role("menuitem", name="Modifier", exact=True)).to_have_count(0)
            await expect(page.get_by_role("menuitem", name="Changer le statut", exact=True)).to_have_count(0)
            await page.get_by_role("menuitem", name="Voir détails", exact=True).click()
            await expect(page.get_by_text("Brouillon", exact=True)).to_have_count(2)
            await expect(page.get_by_role("link", name="Ouvrir le lien", exact=True)).to_have_attribute(
                "href", "https://example.com/affiche"
            )

            await page.goto(BASE + "/templates", wait_until="domcontentloaded")
            await expect(page.get_by_role("heading", name="TEST Concert", exact=True)).to_be_visible()
            await expect(page.get_by_role("heading", name="Créer un modèle", exact=True)).to_have_count(0)
            await expect(page.get_by_role("button", name="Utiliser ce modèle", exact=True)).to_have_count(0)

            await page.goto(BASE + "/clients", wait_until="domcontentloaded")
            await page.get_by_placeholder("Rechercher un client...").fill("second-contact")
            contacts_button = page.get_by_role("button", name="Voir les 2 contacts de TEST Client CRM")
            await contacts_button.click()
            directory = page.get_by_role("dialog", name="Contacts de TEST Client CRM")
            await expect(directory.get_by_role("link", name="second-contact@example.com")).to_have_attribute(
                "href", "mailto:second-contact@example.com"
            )
            await expect(directory.get_by_role("link", name="+33123456789")).to_have_attribute("href", "tel:+33123456789")
            await page.keyboard.press("Escape")
            await expect(contacts_button).to_be_focused()
            await expect(page.get_by_role("button", name="Actions pour TEST Client CRM")).to_have_count(0)
            await expect(page.get_by_role("button", name="Nouveau client", exact=True)).to_have_count(0)

            await page.goto(
                BASE + "/review#token=" + "x" * 43, wait_until="networkidle"
            )
            assert "#" not in page.url
            await page.get_by_label("Votre nom", exact=True).fill("TEST Client")
            await page.get_by_label("Votre retour", exact=True).fill("Changer le titre")
            await page.get_by_role(
                "button", name="Demander des modifications", exact=True
            ).click()
            await expect(
                page.get_by_text(
                    "Votre demande de modifications a été enregistrée.", exact=True
                )
            ).to_be_visible()
            await page.screenshot(path=str(OUT / f"review-{width}.png"), full_page=True)
            assert not errors, errors
            await context.close()
            print(
                f"PASS workflows {width}px: templates, events, search, deliverables, calendar, billing, CRM and external review",
                flush=True,
            )
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
