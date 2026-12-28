import { Component, type ErrorInfo, type ReactNode } from "react";

interface ErrorBoundaryProps {
  children: ReactNode;
}

interface ErrorBoundaryState {
  hasError: boolean;
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { hasError: false };

  static getDerivedStateFromError(): ErrorBoundaryState {
    return { hasError: true };
  }

  componentDidCatch(_error: Error, _info: ErrorInfo) {
    // Error is handled with a recovery screen instead of a blank page.
  }

  private handleReload = () => {
    window.location.reload();
  };

  private handleGoHome = () => {
    window.location.hash = "#/home";
    window.location.reload();
  };

  render() {
    if (this.state.hasError) {
      return (
        <main
          className="wrap"
          style={{ minHeight: "100dvh", display: "grid", placeItems: "center", padding: "32px 0" }}
        >
          <section className="card" role="alert" style={{ maxWidth: 480, width: "100%", textAlign: "center" }}>
            <span className="label">Unexpected error</span>
            <h1 style={{ marginTop: 10, fontSize: "clamp(28px, 4vw, 38px)" }}>
              Something went <span className="accent">wrong.</span>
            </h1>
            <p className="muted" style={{ marginTop: 10 }}>
              Please reload the page to continue. Your saved results are safe.
            </p>
            <div style={{ display: "flex", gap: 10, justifyContent: "center", flexWrap: "wrap", marginTop: 22 }}>
              <button type="button" className="btn" onClick={this.handleReload}>
                Reload page
              </button>
              <button type="button" className="btn outline" onClick={this.handleGoHome}>
                Go home
              </button>
            </div>
          </section>
        </main>
      );
    }

    return this.props.children;
  }
}
