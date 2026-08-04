// Suspect-Search portal navigation. Scenario UI lives in this app's own views/.
export const menuItems = [
  { title: "Dashboard", icon: "heroicons-outline:home", link: "/" },
  { title: "Cameras", icon: "heroicons-outline:video-camera", link: "/cameras", perm: "suspect.camera.read" },
  { title: "Live", icon: "heroicons-outline:signal", link: "/live", perm: "suspect.camera.read" },
  { title: "FRS Events", icon: "heroicons-outline:bolt", link: "/frs-events", perm: "suspect.camera.read" },
  { title: "Investigate", icon: "heroicons-outline:magnifying-glass-circle", link: "/investigate", perm: "suspect.camera.read" },
  { title: "Search", icon: "heroicons-outline:magnifying-glass", link: "/search", perm: "suspect.search" },
  { title: "Audit", icon: "heroicons-outline:clipboard-document-list", link: "/audit", perm: "audit.read" },
  {
    title: "Settings",
    icon: "heroicons-outline:cog-6-tooth",
    children: [
      { title: "Users", icon: "heroicons-outline:users", link: "/users", perm: "user.read" },
      { title: "Roles & Permissions", icon: "heroicons-outline:shield-check", link: "/roles", perm: "role.read" },
      { title: "API Keys", icon: "heroicons-outline:key", link: "/api-keys", perm: "apikey.manage" },
      { title: "Branding", icon: "heroicons-outline:swatch", link: "/branding", perm: "branding.manage" },
      { title: "Channels", icon: "heroicons-outline:bell-alert", link: "/channels", perm: "settings.manage" },
      { title: "Eocortex Server", icon: "heroicons-outline:server-stack", link: "/eocortex", perm: "suspect.settings.manage" },
      { title: "Eocortex Config", icon: "heroicons-outline:rectangle-stack", link: "/eocortex-config", perm: "suspect.settings.manage" },
      { title: "Email Templates", icon: "heroicons-outline:envelope", link: "/email-templates", perm: "settings.manage" },
      { title: "General", icon: "heroicons-outline:adjustments-horizontal", link: "/general", perm: "settings.manage" },
      { title: "System Health", icon: "heroicons-outline:heart", link: "/system-health", perm: "system.read" },
      { title: "License", icon: "heroicons-outline:check-badge", link: "/license" },
    ],
  },
];
