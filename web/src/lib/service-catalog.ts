/** Services a dealer may put on a client's bill. The price is the dealer's. */

export type ServiceCadence = "monthly" | "once";

export type CatalogService = {
  id: string;
  group: string;
  name: string;
  detail: string;
  cadence: ServiceCadence;
};

export const SERVICE_CATALOG: CatalogService[] = [
  { id: "share", group: "Setup and installation", name: "Copier setup and sharing", detail: "Find the copiers and share them from one office PC.", cadence: "once" },
  { id: "driver", group: "Setup and installation", name: "Driver install", detail: "Install the driver once, with the office's print defaults, and send it to every PC.", cadence: "once" },
  { id: "driverless", group: "Setup and installation", name: "Printing from Macs and phones", detail: "People print from the normal print menu, with no driver.", cadence: "once" },
  { id: "scan-email", group: "Setup and installation", name: "Scan to email", detail: "Connect the copier to the office email.", cadence: "once" },
  { id: "address-book", group: "Setup and installation", name: "Address book", detail: "Load staff email addresses into the copier.", cadence: "once" },
  { id: "scan-folder", group: "Setup and installation", name: "Scan to folder", detail: "Send each person's scans to a folder on the network.", cadence: "once" },
  { id: "new-employee", group: "Setup and installation", name: "New-employee setup", detail: "Add a person to scanning and the address book.", cadence: "once" },
  { id: "ip-fix", group: "Keeping it running", name: "Automatic address fix", detail: "Printing keeps working when a copier gets a new IP address.", cadence: "monthly" },
  { id: "queue", group: "Keeping it running", name: "Print queue management", detail: "See and clear stuck jobs without a visit.", cadence: "monthly" },
  { id: "copier-check", group: "Keeping it running", name: "Copier checks", detail: "Confirm sign-in, scan to email, and the address book.", cadence: "monthly" },
  { id: "live-status", group: "Monitoring", name: "Live status", detail: "Jams, trays, doors, and error codes.", cadence: "monthly" },
  { id: "inspection", group: "Monitoring", name: "Inspection and security check", detail: "Check the admin password and settings that leave the copier exposed.", cadence: "monthly" },
  { id: "forecast", group: "Monitoring", name: "Supplies and parts forecast", detail: "Days of toner left, and parts such as the drum and fuser nearing end of life.", cadence: "monthly" },
  { id: "remote-view", group: "Monitoring", name: "Remote dealer view", detail: "The office is on the dealer dashboard.", cadence: "monthly" },
  { id: "service-call", group: "Service programs", name: "Service call", detail: "A visit with the error code and the part already known.", cadence: "once" },
  { id: "toner", group: "Service programs", name: "Automatic toner delivery", detail: "Toner ships before it runs out.", cadence: "monthly" },
  { id: "meters", group: "Service programs", name: "Meter reads", detail: "Page counts for the bill, without calling the office.", cadence: "monthly" },
  { id: "alerts", group: "Service programs", name: "Alerts by email or text", detail: "The dealer is told first.", cadence: "monthly" },
  { id: "usage-report", group: "Service programs", name: "Usage report", detail: "Pages, color versus black, and which copier is overused.", cadence: "monthly" },
  { id: "lease", group: "Service programs", name: "Lease and upgrade advice", detail: "A copier near lease end, end of life, or the wrong size for its volume.", cadence: "once" },
  { id: "move", group: "Service programs", name: "Move or add a copier", detail: "Put a copier on the office PC so it is available on every computer.", cadence: "once" },
  { id: "managed", group: "Add-ons", name: "Managed print", detail: "One monthly fee per copier for the office's print service.", cadence: "monthly" },
  { id: "compliance", group: "Add-ons", name: "Security compliance report", detail: "Proof for a medical, legal, or financial office that the copiers are locked down.", cadence: "monthly" },
  { id: "helpdesk", group: "Add-ons", name: "Remote helpdesk", detail: "Copier problems answered from what TraKoRi shows, without a visit.", cadence: "monthly" },
];

export function catalogService(id: string): CatalogService | undefined {
  return SERVICE_CATALOG.find((item) => item.id === id);
}

export function catalogGroups(): string[] {
  const groups: string[] = [];
  for (const item of SERVICE_CATALOG) {
    if (!groups.includes(item.group)) groups.push(item.group);
  }
  return groups;
}
