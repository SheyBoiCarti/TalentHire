import DashboardClient from '@/components/dashboard-client';

export default function Dashboard() {
  const isDemo = process.env.APP_DEMO_MODE === 'synthetic';
  return <DashboardClient isDemo={isDemo} />;
}
