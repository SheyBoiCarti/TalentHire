import DashboardClient from '@/components/dashboard-client';

export const dynamic = 'force-dynamic';

export default function Dashboard() {
  const isDemo = process.env.APP_DEMO_MODE === 'synthetic';
  return <DashboardClient isDemo={isDemo} />;
}
