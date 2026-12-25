import {
  Bot,
  Building2,
  CalendarClock,
  FlaskConical,
  LayoutDashboard,
  LayoutTemplate,
  MessagesSquare,
  PlayCircle,
  Settings,
  Sparkles,
  UsersRound,
  Workflow,
  Wrench,
  type LucideIcon,
} from 'lucide-react';

export interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  end?: boolean;
  description: string;
}

export interface NavGroup {
  label: string;
  items: NavItem[];
}

export const NAV_GROUPS: NavGroup[] = [
  {
    label: 'Operate',
    items: [
      { to: '/', label: 'Mission Control', icon: LayoutDashboard, end: true, description: 'Your command center for the virtual company' },
      { to: '/agents', label: 'Agents', icon: Bot, description: 'Design and test your AI teammates' },
      { to: '/workflows', label: 'Workflows', icon: Workflow, description: 'Deterministic multi-step orchestration' },
      { to: '/hives', label: 'Hives', icon: UsersRound, description: 'Coordinated AI teams with review loops' },
      { to: '/runs', label: 'Runs', icon: PlayCircle, description: 'Every execution, live or historical' },
      { to: '/evaluations', label: 'Evaluations', icon: FlaskConical, description: 'Benchmark agents against a golden task corpus' },
    ],
  },
  {
    label: 'Collaborate',
    items: [
      { to: '/conversations', label: 'Conversations', icon: MessagesSquare, description: 'Chat with the Consultant or dispatch work' },
      { to: '/consultant', label: 'Team Architect', icon: Sparkles, description: 'Turn a prompt into a team blueprint' },
    ],
  },
  {
    label: 'Automate',
    items: [
      { to: '/schedules', label: 'Schedules', icon: CalendarClock, description: 'Run work on a date, interval or cron' },
      { to: '/templates', label: 'Templates', icon: LayoutTemplate, description: 'Start from a proven team or pipeline' },
    ],
  },
  {
    label: 'Configure',
    items: [
      { to: '/library', label: 'Tools & Skills', icon: Wrench, description: 'Capabilities your agents can call or learn' },
      { to: '/tenants', label: 'Tenants & Apps', icon: Building2, description: 'Manage tenant accounts and their Apps' },
      { to: '/settings', label: 'Settings', icon: Settings, description: 'System status, config and preferences' },
    ],
  },
];

export const NAV_ITEMS: NavItem[] = NAV_GROUPS.flatMap((group) => group.items);

export function findNavItem(pathname: string): NavItem | undefined {
  const sorted = [...NAV_ITEMS].sort((a, b) => b.to.length - a.to.length);
  return sorted.find((item) => (item.end ? pathname === item.to : pathname === item.to || pathname.startsWith(`${item.to}/`)));
}

export function isNavActive(item: NavItem, pathname: string): boolean {
  if (item.end) return pathname === item.to;
  return pathname === item.to || pathname.startsWith(`${item.to}/`);
}
