import type { Metadata } from 'next';
import Providers from './providers';
import './globals.css';
export const metadata: Metadata = { title: 'TalentVector · Local workspace', description: 'Your local hiring workspace, grounded in evidence.' };
export default function RootLayout({ children }: { children: React.ReactNode }) {
  return <html lang="en"><body><Providers>{children}</Providers></body></html>;
}
