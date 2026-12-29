'use client';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { Cookie } from 'lucide-react';
import { useSubscriptionStore, navigationMatches } from '@/store/subscriptionStore';
import { CookiePreferencesButton } from '@/components/CookieConsent';
import { NavigationIcon } from './navigation-icons';

const itemClass = 'flex min-h-[58px] min-w-0 flex-1 flex-col items-center gap-1 rounded-lg px-1 py-1 text-center text-[10px] font-medium leading-tight';

export function MobileBottomNav() {
  const pathname = usePathname();
  const navigation = useSubscriptionStore(s => s.navigation);
  const items = Object.values(navigation || {}).flat().filter(i => ['/today', '/projects', '/events', '/discovery'].includes(i.path));
  return <nav aria-label="Accès rapides" className="safe-bottom lg:hidden fixed bottom-0 inset-x-0 z-30 flex justify-around border-t bg-card/95 px-2 pt-2 backdrop-blur-md">
    {items.map(i => {
      const active = navigationMatches(i, pathname);
      return <Link aria-current={active ? 'page' : undefined} className={`${itemClass} hover:no-underline ${active ? 'text-primary' : 'text-muted-foreground'}`} key={i.path} href={i.path}><NavigationIcon name={i.icon} className="h-5 w-5 shrink-0" /><span className="max-w-full break-words">{i.label}</span></Link>;
    })}
    <CookiePreferencesButton className={`${itemClass} text-muted-foreground`}>
      <Cookie className="h-5 w-5 shrink-0" aria-hidden="true" />
      <span>Cookies</span>
    </CookiePreferencesButton>
  </nav>;
}
