import type { Metadata } from 'next';
import { AppShell } from '@/components/app-shell';
import Providers from './providers';
import './globals.css';
export const metadata: Metadata = { title: 'TalentHire · Local workspace', description: 'Local recruitment workspace.' };
export default function RootLayout({ children }: { children: React.ReactNode }) {
  return <html lang="en"><body><Providers><AppShell>{children}</AppShell></Providers></body></html>;
}
