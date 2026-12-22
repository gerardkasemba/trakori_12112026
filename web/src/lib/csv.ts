/** A spreadsheet file. Quotes a cell when it contains a comma, quote or line break. */
export function toCsv(rows: (string | number | null | undefined)[][]): string {
  return (
    rows
      .map((row) =>
        row
          .map((cell) => {
            const text = cell == null ? "" : String(cell);
            return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
          })
          .join(","),
      )
      .join("\r\n") + "\r\n"
  );
}
