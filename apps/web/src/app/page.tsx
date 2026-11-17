'use client';
import Link from 'next/link';
import { useQuery } from '@tanstack/react-query';
import type { components } from '../../../../packages/api-types';
import { Button } from '@/components/ui/button';
import { request } from '@/lib/api';
type Health = components['schemas']['HealthRead'];
export default function Dashboard() {
  const health = useQuery({ queryKey: ['health'], queryFn: () => request<Health>('/health') });
  return <main>
    <header className="masthead"><Link href="/" aria-label="TalentVector home" className="wordmark"><span className="brand-mark" aria-hidden="true">tv</span>TalentVector</Link><span className="local-label"><span /> Local workspace</span></header>
    <section className="intro"><p className="eyebrow">A FOUNDATION FOR BETTER DECISIONS</p><h1>Your local hiring workspace</h1><p className="lede">A clearer view of candidate evidence.<br />A considered decision, always yours.</p></section>
    <section className="workspace-card" aria-labelledby="status-title"><div className="card-heading"><span className="section-index">01 / WORKSPACE</span><span className="phase-label">Foundation</span></div><div className="status-layout"><div><h2 id="status-title">A place to begin.</h2><p>Your workspace opens directly on this machine. The application foundation is ready for the recruitment tools to come.</p><p className="privacy-note">No account or AI provider is needed to start.</p></div><div className="connection-panel"><span className="connection-label">SYSTEM CONNECTION</span><p role="status" className={health.isError ? 'connection error' : 'connection'}><span aria-hidden="true" />{health.isPending ? 'Checking connection…' : health.isError ? 'Connection unavailable' : 'Database connected'}</p><p className="connection-detail">{health.isError ? 'Check that the local services are running, then try again.' : 'Your local services are responding.'}</p><Button variant="outline" onClick={() => health.refetch()} disabled={health.isFetching}>Check connection <span aria-hidden="true">↗</span></Button></div></div></section>
    <footer><span>Built around evidence. Guided by people.</span><span>TalentVector / Local-first</span></footer>
  </main>;
}
