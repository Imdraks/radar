"use client";
import { createContext, useContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import Script from "next/script";
import Link from "next/link";
import { usePathname } from "next/navigation";
import legal from "@/config/legal.json";
import { analyticsId, CONSENT_VERSION, consentExpiresAt, readConsent, type ConsentState } from "@/lib/consent";
import { cn } from "@/lib/utils";

const consentKey = "cookie-consent";
const maxTimeoutMs = 2_147_483_647;
const preferencesPanelId = "radar-cookie-choices";
const CookiePreferencesContext = createContext<{
  expanded: boolean;
  open: (trigger: HTMLButtonElement) => void;
} | null>(null);

export function CookiePreferencesButton({ children, className }: { children: ReactNode; className: string }) {
  const preferences = useContext(CookiePreferencesContext);
  if (!preferences) return null;

  return <button
    type="button"
    aria-label="Préférences cookies"
    title="Préférences cookies"
    aria-expanded={preferences.expanded}
    aria-controls={preferences.expanded ? preferencesPanelId : undefined}
    className={cn("focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary", className)}
    onClick={event => preferences.open(event.currentTarget)}
  >{children}</button>;
}

function setAnalyticsDisabled(disabled: boolean) {
  if (analyticsId) Reflect.set(window, `ga-disable-${analyticsId}`, disabled);
}

function clearAnalyticsCookies() {
  const labels=location.hostname.split(".");
  const domains=["",location.hostname,...labels.slice(0,-1).map((_,i)=>"."+labels.slice(i).join("."))];
  for (const cookie of document.cookie.split(";")) {
    const name=cookie.split("=")[0].trim();
    if (/^(_ga|_gid|_gat)/.test(name)) for (const domain of domains) document.cookie=`${name}=; Max-Age=0; path=/`+(domain?`; domain=${domain}`:"");
  }
}

function revokeAnalytics() {
  setAnalyticsDisabled(true);
  clearAnalyticsCookies();
}

export default function CookieConsent({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const measuredPage = pathname === "/" || pathname === "/pricing";
  const [consent,setConsent]=useState<ConsentState|null>(null);
  const [consentLoaded, setConsentLoaded] = useState(false);
  const [preferencesOpened, setPreferencesOpened] = useState(false);
  const [details,setDetails]=useState(false);
  const [analytics,setAnalytics]=useState(false);
  const visible = preferencesOpened || (consentLoaded && measuredPage && !consent);
  const panel = useRef<HTMLElement>(null);
  const opener = useRef<HTMLButtonElement | null>(null);
  useEffect(() => {
    if (!analyticsId) {
      clearAnalyticsCookies();
      return;
    }

    function syncConsent() {
      let saved: ConsentState | null = null;
      try {
        saved = readConsent(localStorage.getItem(consentKey));
      } catch {
        // Without readable storage, wait for a fresh choice on this page.
      }
      if (saved?.analytics !== "granted") revokeAnalytics();
      setConsent(saved);
      setAnalytics(saved?.analytics === "granted");
      setConsentLoaded(true);
    }

    function handleStorage(event: StorageEvent) {
      if (event.key === consentKey || event.key === null) syncConsent();
    }

    function handlePageShow(event: PageTransitionEvent) {
      if (event.persisted) syncConsent();
    }

    syncConsent();
    window.addEventListener("storage", handleStorage);
    window.addEventListener("pageshow", handlePageShow);
    return () => {
      window.removeEventListener("storage", handleStorage);
      window.removeEventListener("pageshow", handlePageShow);
    };
  }, []);

  useEffect(() => {
    if (!consent) return;
    const expiresAt = consentExpiresAt(consent.chosenAt);
    let timer: number | undefined;

    function checkExpiry() {
      window.clearTimeout(timer);
      const remaining = expiresAt - Date.now();
      if (remaining > 0) {
        // A browser timer cannot span the full six-month validity period.
        timer = window.setTimeout(checkExpiry, Math.min(remaining, maxTimeoutMs));
        return;
      }
      revokeAnalytics();
      setConsent(null);
      setAnalytics(false);
      setDetails(false);
    }

    checkExpiry();
    document.addEventListener("visibilitychange", checkExpiry);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", checkExpiry);
    };
  }, [consent]);

  function openPreferences(trigger: HTMLButtonElement) {
    if (visible) {
      panel.current?.focus();
      return;
    }
    opener.current = trigger;
    setAnalytics(consent?.analytics === "granted");
    setPreferencesOpened(true);
  }

  useEffect(() => {
    if (!opener.current) return;
    if (visible) {
      panel.current?.focus();
    } else {
      opener.current.focus();
      opener.current = null;
    }
  }, [visible]);

  const save = (granted: boolean) => {
    if (!granted) revokeAnalytics();
    const value: ConsentState = {
      version: CONSENT_VERSION,
      chosenAt: new Date().toISOString(),
      analytics: granted ? "granted" : "denied",
    };
    try {
      localStorage.setItem(consentKey, JSON.stringify(value));
    } catch {
      // The choice can still be applied on this page.
    }
    setConsent(value);
    setPreferencesOpened(false);
    setDetails(false);
  };

  const choiceClass="radar-button rounded-lg border border-primary/25 bg-background px-4 py-2 text-sm font-medium text-foreground hover:bg-accent focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary";
  if (!analyticsId) return children;

  return <CookiePreferencesContext.Provider value={{ expanded: visible, open: openPreferences }}>
    {children}
    <ConsentAnalytics consent={consent} pathname={pathname} measuredPage={measuredPage}/>
    <CookiePreferencesButton className={`radar-cookie-preferences fixed bottom-2 right-3 z-50 rounded border bg-popover px-2 py-1 text-xs text-popover-foreground shadow-sm ${visible ? "hidden" : ""}`}>
      Préférences cookies
    </CookiePreferencesButton>
    {visible && <aside id={preferencesPanelId} ref={panel} tabIndex={-1} aria-label="Choix des cookies" className="fixed bottom-0 left-0 right-0 z-[9999] max-h-dvh overflow-y-auto overscroll-contain p-4">
    <div className="mx-auto max-w-2xl rounded-2xl border bg-popover p-5 text-popover-foreground shadow-xl">
      <h2 className="font-semibold">Respect de votre vie privée</h2>
      <p className="mt-2 text-sm leading-relaxed">Le fonctionnement et la sécurité utilisent des stockages nécessaires. Avec votre accord uniquement, Google Analytics mesure l’audience de l’accueil public et de la page des offres. Refuser ne limite pas l’accès. Le choix est valable six mois et peut être retiré à tout moment.</p>
      <p className="mt-2 text-xs">{legal.companyName ? `Éditeur : ${legal.companyName}.` : `Entreprise prévue pour Radar : ${legal.plannedPublisherName}.`} Prestataire de mesure : Google. Aucune publicité personnalisée n’est activée par ce choix.</p>
      {details && <label className="mt-3 flex items-start gap-3 rounded-lg bg-primary/5 p-3 text-sm"><input type="checkbox" checked={analytics} onChange={e=>setAnalytics(e.target.checked)} className="mt-1"/><span>Mesure d’audience Google Analytics. Les données peuvent être pseudonymes ; elles ne sont pas présentées comme anonymes.</span></label>}
      <div className="mt-4 flex flex-wrap gap-2">
        <button type="button" onClick={()=>save(false)} className={choiceClass}>Tout refuser</button>
        <button type="button" onClick={()=>save(true)} className={choiceClass}>Tout accepter</button>
        <button type="button" onClick={()=>details?save(analytics):setDetails(true)} className={choiceClass}>{details?"Enregistrer mes choix":"Personnaliser"}</button>
      </div>
      <p className="mt-3 text-xs"><Link className="underline" href="/cookies">Cookies et durées</Link> · <Link className="underline" href="/privacy">Confidentialité et destinataires</Link></p>
    </div>
  </aside>}
  </CookiePreferencesContext.Provider>;
}

function ConsentAnalytics({ consent, pathname, measuredPage }: {
  consent: ConsentState | null;
  pathname: string;
  measuredPage: boolean;
}) {
  const [ready, setReady] = useState(false);
  const enabled = measuredPage && consent?.analytics === "granted" &&
    consentExpiresAt(consent.chosenAt) > Date.now();

  useLayoutEffect(() => setAnalyticsDisabled(!enabled), [enabled]);

  useEffect(() => {
    if (!enabled || !ready) return;
    window.gtag?.("event", "page_view", {
      page_location: `${location.origin}${pathname}`,
      page_referrer: "",
      page_title: pathname === "/" ? "Radar" : "Offres Radar",
    });
  }, [enabled, pathname, ready]);

  if (!enabled || !analyticsId) return null;
  return <>
    <Script id="radar-consent-config" strategy="afterInteractive">{`window.dataLayer=window.dataLayer||[];window.gtag=function(){window.dataLayer.push(arguments)};window.gtag('consent','default',{analytics_storage:'granted',ad_storage:'denied',ad_user_data:'denied',ad_personalization:'denied'});window.gtag('js',new Date());window.gtag('config','${analyticsId}',{send_page_view:false,allow_google_signals:false,allow_ad_personalization_signals:false,cookie_expires:15552000,cookie_update:false});`}</Script>
    <Script
      src={`https://www.googletagmanager.com/gtag/js?id=${analyticsId}`}
      strategy="afterInteractive"
      referrerPolicy="no-referrer"
      onReady={() => setReady(true)}
    />
  </>;
}
