import { Link } from "react-router";

export default function NotFound() {
  return (
    <div className="center-page">
      <div className="card auth-card">
        <h1>Page not found</h1>
        <p className="sub">This page doesn't exist, or you don't have access to it.</p>
        <Link className="btn quiet" to="/">
          Go to my home page
        </Link>
      </div>
    </div>
  );
}
