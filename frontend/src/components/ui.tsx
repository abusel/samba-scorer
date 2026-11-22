import type { ComponentProps, ReactNode } from "react";
import { Link, useNavigate } from "react-router";
import { initial as initialOf } from "../lib/game";
import { ChevronLeft, Info } from "./icons";

const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");
export { cx };

/** Dark phone-width page. On desktop it centers as a column. */
export function Screen({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className="min-h-dvh bg-navy">
      <div
        className={cx(
          "mx-auto flex min-h-dvh w-full max-w-[430px] flex-col overflow-x-clip bg-navy text-snow",
          className,
        )}
      >
        {children}
      </div>
    </div>
  );
}

const circleBtn =
  "flex size-11 shrink-0 items-center justify-center rounded-full border border-mist/18 text-snow no-underline hover:bg-mist/8";

export function BackButton({ to, label = "Back" }: { to?: string; label?: string }) {
  const navigate = useNavigate();
  if (to)
    return (
      <Link to={to} aria-label={label} className={circleBtn}>
        <ChevronLeft />
      </Link>
    );
  return (
    <button type="button" aria-label={label} onClick={() => navigate(-1)} className={circleBtn}>
      <ChevronLeft />
    </button>
  );
}

export function IconButton({ label, children, ...rest }: { label: string } & ComponentProps<"button">) {
  return (
    <button type="button" aria-label={label} className={circleBtn} {...rest}>
      {children}
    </button>
  );
}

export function TopBar({ back, title, subtitle, right }: {
  back?: ReactNode;
  title: ReactNode;
  subtitle?: ReactNode;
  right?: ReactNode;
}) {
  return (
    <header className="flex h-[60px] items-center justify-between px-4 pt-3">
      {back ?? <span className="w-11" />}
      <div className="flex min-w-0 flex-col items-center gap-[3px] text-center">
        <span className="text-sm font-semibold">{title}</span>
        {subtitle && <span className="truncate text-xs text-mist tabular-nums">{subtitle}</span>}
      </div>
      <span className="flex w-11 justify-end text-right text-[13px] text-mist">{right}</span>
    </header>
  );
}

export function StepBar({ total, current }: { total: number; current: number }) {
  return (
    <div
      aria-hidden="true"
      className="grid gap-1 px-6 pt-3.5"
      style={{ gridTemplateColumns: `repeat(${total}, minmax(0, 1fr))` }}
    >
      {Array.from({ length: total }, (_, i) => (
        <span
          key={i}
          className={cx("h-[3px] rounded-full", i < current - 1 ? "bg-sky" : i === current - 1 ? "bg-snow" : "bg-mist/18")}
        />
      ))}
    </div>
  );
}

/** Eyebrow + serif headline + supporting line. Wrap highlighted words in <Em>. */
export function Intro({ eyebrow, title, children, className }: {
  eyebrow?: ReactNode;
  title: ReactNode;
  children?: ReactNode;
  className?: string;
}) {
  return (
    <div className={cx("flex flex-col gap-2.5 px-6 pt-6 pb-6", className)}>
      {eyebrow && <p className="text-[13px] font-semibold text-sky">{eyebrow}</p>}
      <h1 className="font-serif text-[30px] leading-[1.2] font-normal tracking-[-0.01em]">{title}</h1>
      {children && <p className="text-sm leading-normal text-mist">{children}</p>}
    </div>
  );
}

export const Em = ({ children }: { children: ReactNode }) => <span className="text-sky">{children}</span>;

/** The white panel that slides up under the dark intro. */
export function Sheet({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <section
      className={cx(
        "sheet flex flex-1 flex-col gap-3.5 rounded-t-3xl bg-white px-5 pt-6 pb-[calc(28px+env(safe-area-inset-bottom))] text-navy",
        className,
      )}
    >
      {children}
    </section>
  );
}

const primary =
  "flex h-[52px] w-full items-center justify-center gap-2 rounded-[10px] bg-ruth px-4 text-base font-semibold text-snow no-underline shadow-cta transition-colors hover:bg-ruth-hover disabled:cursor-not-allowed disabled:bg-ruth/45 disabled:text-snow/70 disabled:shadow-none";
const ghost =
  "flex h-[52px] w-full items-center justify-center gap-2 rounded-[10px] border border-mist/24 px-4 text-base font-semibold text-snow no-underline hover:bg-mist/6 disabled:opacity-50";
const light =
  "flex h-12 w-full items-center justify-center rounded-[10px] border border-line bg-white text-sm font-semibold text-muted hover:bg-quiet";

const variants = { primary, ghost, light } as const;
type Variant = keyof typeof variants;

export function Button({ variant = "primary", className, ...rest }: { variant?: Variant } & ComponentProps<"button">) {
  return <button type="button" className={cx(variants[variant], className)} {...rest} />;
}

export function LinkButton({ variant = "primary", className, ...rest }: { variant?: Variant } & ComponentProps<typeof Link>) {
  return <Link className={cx(variants[variant], className)} {...rest} />;
}

/** Bottom-pinned CTA area inside a Sheet. */
export const Footer = ({ children }: { children: ReactNode }) => (
  <div className="mt-auto flex flex-col gap-2.5 pt-2">{children}</div>
);

export function Avatar({ name, side, size = 40, className }: {
  name: string;
  /** Team 1 is "us" blue, team 2 is pale. */
  side: 0 | 1;
  size?: number;
  className?: string;
}) {
  return (
    <span
      aria-hidden="true"
      className={cx(
        "flex shrink-0 items-center justify-center rounded-full font-semibold",
        side === 0 ? "bg-ruth text-snow" : "bg-mist text-navy",
        className,
      )}
      style={{ width: size, height: size, fontSize: Math.round(size * 0.35) }}
    >
      {initialOf(name)}
    </span>
  );
}

export function Note({ children, icon }: { children: ReactNode; icon?: ReactNode }) {
  return (
    <div className="flex items-start gap-3 rounded-xl bg-quiet px-4 py-3.5">
      <span className="mt-px shrink-0 text-ruth">{icon ?? <Info />}</span>
      <span className="text-[13px] leading-[1.45] text-navy">{children}</span>
    </div>
  );
}

export function Field({ label, id, className, ...input }: { label: string; id: string } & ComponentProps<"input">) {
  return (
    <div className={cx("flex min-w-0 flex-col gap-1.5", className)}>
      <label htmlFor={id} className="text-[13px] font-semibold">
        {label}
      </label>
      <input
        id={id}
        className="h-12 w-full rounded-[10px] border border-line px-3.5 text-base text-navy placeholder:text-muted focus:border-navy focus:outline-2 focus:outline-offset-1 focus:outline-ruth"
        {...input}
      />
    </div>
  );
}

export function Spinner({ className }: { className?: string }) {
  return (
    <span
      role="status"
      aria-label="Loading"
      className={cx("inline-block size-5 animate-spin rounded-full border-2 border-current border-r-transparent", className)}
    />
  );
}

export function LoadingScreen() {
  return (
    <Screen className="items-center justify-center">
      <Spinner className="text-sky" />
    </Screen>
  );
}

export function ErrorScreen({ message, to = "/" }: { message: string; to?: string }) {
  return (
    <Screen className="items-center justify-center gap-4 px-8 text-center">
      <p className="font-serif text-2xl">Something went wrong.</p>
      <p className="text-sm text-mist">{message}</p>
      <LinkButton to={to} variant="ghost" className="mt-4">
        Back to start
      </LinkButton>
    </Screen>
  );
}
