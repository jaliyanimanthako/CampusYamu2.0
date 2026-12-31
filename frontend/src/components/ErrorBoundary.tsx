import { Component, type ErrorInfo, type ReactNode } from "react";
import { cx } from "../styles/tiles/cx.ts";

const c = cx();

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
        <div className={c("pg")}>
          <main className={c("wrap")}>
            <section className={c("box wait")} role="alert">
              <p className={c("kick")}>Unexpected error</p>
              <h1>
                Something went <em>wrong</em>
              </h1>
              <p>Please reload the page to continue. Your saved results are safe.</p>
              <div className={c("row")}>
                <button type="button" className={c("btn")} onClick={this.handleReload}>
                  Reload page
                </button>
                <button type="button" className={c("btn line")} onClick={this.handleGoHome}>
                  Go home
                </button>
              </div>
            </section>
          </main>
        </div>
      );
    }

    return this.props.children;
  }
}
