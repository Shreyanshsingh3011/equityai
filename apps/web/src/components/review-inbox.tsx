import type { ReactNode } from 'react';
import Link from 'next/link';
import { Bell, CalendarDays, ClipboardList, NotebookPen } from 'lucide-react';
import { PageTitle } from './shared';

const views = [
  { href: '/reviews', label: 'Review queue', icon: ClipboardList },
  { href: '/reviews/briefing', label: 'Research updates', icon: NotebookPen },
  { href: '/reviews/results', label: 'Results calendar', icon: CalendarDays },
  { href: '/reviews/alerts', label: 'Alerts', icon: Bell },
];

export default function ReviewInbox({ path, children }: { path: string; children: ReactNode }) {
  return (
    <>
      <PageTitle
        title="What changed?"
        description="Review research, portfolio checks, upcoming results, and alerts."
      />
      <nav className="inbox-nav" aria-label="Review inbox">
        {views.map(({ href, label, icon: Icon }) => (
          <Link key={href} href={href} aria-current={path === href ? 'page' : undefined}>
            <Icon size={16} aria-hidden="true" />
            {label}
          </Link>
        ))}
      </nav>
      {children}
    </>
  );
}
