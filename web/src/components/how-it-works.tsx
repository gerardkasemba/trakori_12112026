const branches = [
  {
    title: "Set up once",
    text: "Install each copier's driver on one office computer. No more installing drivers desk by desk.",
    src: "/how/print.jpg",
    alt: "A person at a desk beside the office computer that holds the copier drivers.",
  },
  {
    title: "Everyone prints",
    text: "Windows PCs, Macs and phones on your network can print to your copiers. A new employee is printing in minutes.",
    src: "/how/collect.jpg",
    alt: "A person takes a printed page from a shared office copier.",
  },
  {
    title: "The right copier for each team",
    text: "Put employees in groups by department, and give each group only the copiers it uses. Nobody sends a job to the wrong floor.",
    src: "/how/groups.jpg",
    alt: "Three people standing with two office copiers, as separate departments.",
  },
  {
    title: "Replace a copier without starting over",
    text: "Your address book and scan-to-email settings stay in TraKoRi. When a copier is replaced, one push sends everything to the new one.",
    src: "/how/push.jpg",
    alt: "The office computer, saved contact cards, an envelope, and a hand on a new copier.",
  },
];

export function HowItWorks() {
  return (
    <section id="how" className="scroll-mt-20" aria-labelledby="how-title">
      <h2 id="how-title" className="sr-only">
        How it works
      </h2>
      <ol>
        {branches.map((branch, index) => (
          <li key={branch.title} className={index % 2 === 1 ? "border-t border-line bg-card" : "border-t border-line"}>
            <div className="mx-auto grid max-w-6xl items-center gap-6 px-4 py-10 md:grid-cols-2 md:gap-10 md:px-6 md:py-20">
              <img
                src={branch.src}
                alt={branch.alt}
                className={index % 2 === 1 ? "max-h-72 w-full rounded-2xl object-contain md:order-2 md:max-h-none" : "max-h-72 w-full rounded-2xl object-contain md:max-h-none"}
              />
              <div>
                <span className="flex size-8 items-center justify-center rounded-full bg-olive text-sm font-semibold text-white">
                  {index + 1}
                </span>
                <h3 className="mt-4 text-2xl font-semibold md:text-3xl">{branch.title}</h3>
                <span className="mt-3 block h-0.5 w-12 rounded-full bg-olive" aria-hidden="true" />
                <p className="mt-4 text-muted">{branch.text}</p>
              </div>
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}
