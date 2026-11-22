import { useState, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router";
import { ApiError, tokenStore } from "../api/client";
import { useAuth } from "../api/hooks";
import { Logo, PlayingCard } from "../components/PlayingCard";
import { Button, cx, Em, Screen, Spinner } from "../components/ui";

const darkInput =
  "h-[52px] w-full rounded-[10px] border border-line bg-white px-3.5 text-base text-ink placeholder:text-subtle focus:outline-2 focus:outline-offset-1 focus:outline-ink";

export default function SignIn() {
  const [mode, setMode] = useState<"sign-in" | "register">("sign-in");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const auth = useAuth(mode);
  const navigate = useNavigate();
  const from = (useLocation().state as { from?: string } | null)?.from ?? "/";

  if (tokenStore.get() && !auth.isPending) return <Navigate to={from} replace />;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    auth.mutate({ email, password }, { onSuccess: () => navigate(from, { replace: true }) });
  };

  const error = auth.error instanceof ApiError ? auth.error.message : auth.error ? "Couldn't reach the server. Try again." : null;
  const registering = mode === "register";

  return (
    <Screen>
      <header className="flex h-[68px] items-center justify-center px-6 pt-6">
        <Logo />
      </header>

      <div aria-hidden="true" className="relative h-[178px] shrink-0">
        <div className="absolute top-[34px] left-1/2 -ml-9">
          <PlayingCard rank="A" suit="spades" size="lg" className="origin-[50%_200%] -rotate-16" style={{ width: 72, height: 104 }} />
          <PlayingCard rank="A" suit="clubs" size="lg" className="origin-[50%_200%] rotate-16" style={{ width: 72, height: 104 }} />
          <PlayingCard rank="A" suit="hearts" size="lg" style={{ width: 72, height: 104, top: -6 }} />
        </div>
      </div>

      <div className="flex flex-col items-center gap-2.5 px-8 pt-2 text-center">
        <h1 className="font-serif text-[30px] leading-[1.2] font-normal tracking-[-0.01em]">
          Every hand, <Em>counted</Em>.
        </h1>
        <p className="text-[15px] leading-normal text-subtle">
          {registering
            ? "Create an account to keep your games and running scores on any phone."
            : "Sign in to keep your games and running scores on any phone."}
        </p>
      </div>

      <form onSubmit={submit} className="flex flex-col gap-2.5 px-6 pt-7" noValidate>
        <div className="flex flex-col gap-1.5">
          <label htmlFor="email" className="text-[13px] font-semibold">
            Email
          </label>
          <input
            id="email"
            type="email"
            autoComplete="email"
            placeholder="you@example.com"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
            className={darkInput}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor="password" className="text-[13px] font-semibold">
            Password
          </label>
          <input
            id="password"
            type="password"
            autoComplete={registering ? "new-password" : "current-password"}
            placeholder={registering ? "At least 8 characters" : ""}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            minLength={8}
            className={darkInput}
          />
        </div>

        {error && (
          <p role="alert" className="text-sm text-accent-deep">
            {error}
          </p>
        )}

        <Button type="submit" className="mt-1" disabled={!email || !password || auth.isPending}>
          {auth.isPending ? <Spinner /> : registering ? "Create account" : "Sign in"}
        </Button>

        <p className="pt-2 text-center text-sm text-subtle">
          {registering ? "Already have an account?" : "New here?"}{" "}
          <button
            type="button"
            className={cx("h-11 px-1 font-semibold text-accent-deep hover:text-ink")}
            onClick={() => {
              setMode(registering ? "sign-in" : "register");
              auth.reset();
            }}
          >
            {registering ? "Sign in" : "Create an account"}
          </button>
        </p>
      </form>

      <p className="mt-auto px-10 pt-6 pb-[calc(30px+env(safe-area-inset-bottom))] text-center text-xs leading-normal text-subtle">
        By continuing, you agree to the{" "}
        <a href="#terms" className="text-ink underline hover:text-accent-deep">
          Terms
        </a>{" "}
        and{" "}
        <a href="#privacy" className="text-ink underline hover:text-accent-deep">
          Privacy Policy
        </a>
        .
      </p>
    </Screen>
  );
}
