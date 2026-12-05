import type { Metadata, Viewport } from 'next';
import { BRAND } from '@/lib/brand';
import './globals.css';
import './studio.css';
import './workspace.css';
import './review.css';
import './library.css';
import './pilot.css';
import './earnings.css';
import './global-research.css';
import './research-boards.css';
import './operating.css';
export const metadata: Metadata = {
  title: `${BRAND.name} | ${BRAND.tagline}`,
  description:
    'Explore an explainable 270-metric equity research workspace. Clearly labelled synthetic demo; research only.',
  manifest: '/manifest.webmanifest',
  icons: { icon: '/icon.svg' },
};
export const viewport: Viewport = { width: 'device-width', initialScale: 1, themeColor: '#0b3c32' };
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
