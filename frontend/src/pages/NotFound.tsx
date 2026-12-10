import { Link } from "react-router";

export default function NotFound() {
  return (
    <div className="center-page">
      <div className="signin-card">
        <img className="signin-logo" src="/brand/spm-flow-logo.svg" alt="SPM Flow" />
        <h1 className="signin-h1">Page not found</h1>
        <p className="signin-tagline">This page doesn't exist, or you don't have access to it.</p>
        <Link className="btn quiet" to="/">
          Go to my home page
        </Link>
      </div>
    </div>
  );
}
