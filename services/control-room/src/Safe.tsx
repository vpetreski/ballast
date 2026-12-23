import { Component, type ReactNode } from "react";
import { ARTICLE, REPOSITORY } from "./links.ts";

/** Without this, one error while drawing leaves an empty page. */
export class Safe extends Component<{ children: ReactNode }, { failed: boolean }> {
  override state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  override render() {
    if (!this.state.failed) return this.props.children;
    return (
      <main>
        <p className="failed" role="alert">
          This page could not start in your browser. The <a href={ARTICLE}>article</a> tells the same story
          with a film, and the <a href={REPOSITORY}>code</a> is on GitHub.
        </p>
      </main>
    );
  }
}
