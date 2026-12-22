/** Brands TraKoRi keeps one driver for. The office host matches these names. */
export const DRIVER_BRANDS = [
  "Ricoh",
  "Canon",
  "Kyocera",
  "Xerox",
  "Konica Minolta",
  "Toshiba",
  "HP",
  "Brother",
  "Lexmark",
  "Sharp",
] as const;

export type DriverBrand = (typeof DRIVER_BRANDS)[number];

export function sameBrand(left: string, right: string): boolean {
  return left.trim().toLowerCase().replace(/\s+/g, " ") === right.trim().toLowerCase().replace(/\s+/g, " ");
}

export function knownBrand(value: string): DriverBrand | "" {
  return DRIVER_BRANDS.find((brand) => sameBrand(brand, value)) ?? "";
}
