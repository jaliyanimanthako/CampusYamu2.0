import { useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { only } from "../../styles/tiles/cx.ts";
import sheet from "../../styles/tiles/tiles.module.css";

const c = only(sheet);

// corner radii of a shape: [the shape itself, the bottom corners that cut the person off]
const RADII: Record<string, [string, string]> = {
  sq: ["0", "0"],
  circ: ["50%", "50% 50%"],
  arch: ["50% 50% 0 0", "0"],
  dee: ["0 50% 50% 0", "50% 0"],
  leaf: ["50% 0 50% 0", "50% 0"],
  quar: ["0 100% 0 0", "0"],
  mark: ["50%", "0"],
};
const SHAPES = ["sq", "circ", "triA", "triB", "arch", "dee", "quar", "dia", "leaf"];
const SEATS = ["circ", "arch", "dee", "leaf", "sq"];
const COLOURS = ["--blue", "--blue-ink", "--lav", "--lav-2", "--mustard", "--navy-0"];

// picture: [backdrop colour, height in %]
const FOLK = {
  doctor: [1, 88],
  engineer: [2, 92],
  lawyer: [0, 92],
  agriculture: [2, 88],
  computing: [1, 89],
  sports: [3, 90],
  scientist: [0, 86],
  artist: [2, 88],
  architect: [1, 86],
  astronaut: [0, 79],
  music: [3, 90],
} satisfies Record<string, [number, number]>;
type Who = keyof typeof FOLK;
const EVERYONE = Object.keys(FOLK) as Who[];

type Seed = [shape: string, content?: number | Who];

// five to a row; nobody stands directly under another person, so heads never cover a face
const SEEDS: Record<"signin" | "checking", Seed[]> = {
  signin: [
    ["none"], ["triA", 4], ["none"], ["none"], ["quar", 1],
    ["arch", "doctor"], ["none"], ["circ", "engineer"], ["dee", 4], ["arch", "computing"],
    ["dia", 0], ["dee", "lawyer"], ["mark"], ["circ", "agriculture"], ["sq", 5],
    ["circ", "astronaut"], ["arch", 4], ["sq", 1], ["triB", 0], ["dee", "music"],
  ],
  checking: [
    ["none"], ["quar", 1], ["none"], ["none"], ["dia", 4],
    ["arch", "lawyer"], ["none"], ["circ", "scientist"], ["triB", 4], ["none"],
    ["sq", 1], ["dee", "agriculture"], ["mark"], ["leaf", 3], ["arch", "engineer"],
    ["circ", "doctor"], ["triA", 0], ["arch", 4], ["circ", "music"], ["sq", 5],
    ["triB", 5], ["arch", "computing"], ["circ", "astronaut"], ["quar", 0], ["arch", "artist"],
  ],
};

interface Tile {
  shape: string;
  colour?: number;
  who?: Who;
  /** The person is stepping down, to be replaced by another one. */
  out?: boolean;
}

const any = <T,>(items: readonly T[]): T => items[Math.floor(Math.random() * items.length)];

interface PeopleTilesProps {
  variant: "signin" | "checking";
  /** checking: how many of the five groups of tiles are in (0 to 5). The sign-in page shows all of them at once. */
  stage?: number;
  /** Everyone leaves; only the logo stays, and grows. */
  gone?: boolean;
}

/** People and shapes in a grid of tiles. They come in from the bottom up and then keep changing gently. */
export function PeopleTiles({ variant, stage, gone = false }: PeopleTilesProps) {
  const seeds = SEEDS[variant];
  const rows = seeds.length / 5;
  const [tiles, setTiles] = useState<Tile[]>(() =>
    seeds.map(([shape, x]) => (typeof x === "string" ? { shape, who: x, colour: FOLK[x][0] } : { shape, colour: x })),
  );
  const [entered, setEntered] = useState(false);
  const [settled, setSettled] = useState(0);
  const lastSeat = useRef(-1);
  const calm = useMemo(() => window.matchMedia("(prefers-reduced-motion: reduce)").matches, []);
  const leaving = useMemo(() => seeds.map(() => Math.random() * 350), [seeds]);

  const shown = entered ? (stage ?? 1) : 0;
  // one tile from every row in each group; the logo is in the last
  const groupOf = (i: number) => (variant === "signin" ? 0 : ((i % 5) * 2 + Math.floor(i / 5) + 3) % 5);

  useEffect(() => {
    for (const who of EVERYONE) new Image().src = `/art/people/${who}.webp`;
    const id = window.setTimeout(() => setEntered(true), 60);
    return () => window.clearTimeout(id);
  }, []);

  useEffect(() => {
    const id = window.setTimeout(() => setSettled(shown), 1500);
    return () => window.clearTimeout(id);
  }, [shown]);

  const change = (i: number, next: (tile: Tile, all: Tile[]) => Tile) =>
    setTiles((all) => all.map((tile, k) => (k === i ? next(tile, all) : tile)));

  const morph = (i: number) =>
    change(i, () => ({
      shape: Math.random() < (i < 10 ? 0.4 : 0.1) ? "none" : any(SHAPES), // the top stays airy
      colour: Math.floor(Math.random() * COLOURS.length),
    }));

  const swapPerson = (i: number) => {
    lastSeat.current = i;
    change(i, (tile) => ({ ...tile, out: true }));
    window.setTimeout(
      () =>
        change(i, (_tile, all) => {
          const who = any(EVERYONE.filter((w) => !all.some((x) => x.who === w)));
          return { shape: any(SEATS), who, colour: FOLK[who][0] };
        }),
      calm ? 0 : 450,
    );
  };

  const plain = seeds.flatMap(([shape, x], i) => (typeof x === "string" || shape === "mark" ? [] : [i]));
  const people = seeds.flatMap(([, x], i) => (typeof x === "string" ? [i] : []));

  useEffect(() => {
    if (calm || gone || !entered) return;
    const shapes = window.setInterval(() => {
      if (!document.hidden) morph(any(plain));
    }, 1100);
    const folk = window.setInterval(() => {
      if (!document.hidden) swapPerson(any(people.filter((i) => i !== lastSeat.current)));
    }, 2400);
    return () => {
      window.clearInterval(shapes);
      window.clearInterval(folk);
    };
    // the lists come from the fixed seeds
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [calm, gone, entered]);

  const shuffle = () => {
    if (gone) return;
    plain.forEach(morph);
    people.forEach((i, k) => window.setTimeout(() => swapPerson(i), calm ? 0 : k * 90));
  };

  const cells = tiles.map((tile, i) => {
    const row = Math.floor(i / 5);
    const isNew = groupOf(i) === shown - 1 && settled !== shown;
    const wait = !isNew ? 0 : variant === "signin" ? (i % 5) * 60 + (rows - 1 - row) * 110 : (rows - 1 - row) * 90;
    const [r, rb] = RADII[tile.shape] ?? ["0", "0"];
    const style = {
      "--r": r,
      "--rb": rb,
      "--d": `${calm ? 0 : gone ? (tile.shape === "mark" ? 300 : leaving[i]) : wait}ms`,
      ...(tile.colour != null && { "--c": `var(${COLOURS[tile.colour]})` }),
      ...(tile.who && { "--h": `${FOLK[tile.who][1]}%` }),
    } as CSSProperties;
    return (
      <span key={i} className={c("cell", groupOf(i) < shown && "in", tile.out && "out")} style={style}>
        <span className={c("sh", tile.shape in sheet && tile.shape)}>
          {tile.shape === "mark" && <img src="/brand/logo-whales.svg" alt="" />}
        </span>
        {tile.who && (
          <span className={c("who")}>
            <img src={`/art/people/${tile.who}.webp`} alt="" draggable={false} />
          </span>
        )}
      </span>
    );
  });

  return variant === "signin" ? (
    <button type="button" className={c("mosaic signin", gone && "gone")} aria-label="Shuffle the tiles" onClick={shuffle}>
      {cells}
    </button>
  ) : (
    <div className={c("mosaic checking")} aria-hidden="true">
      {cells}
    </div>
  );
}
