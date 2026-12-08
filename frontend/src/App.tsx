import { useEffect, useState } from "react";
import HomePage from "./pages/HomePage";
import ReviewPage from "./pages/ReviewPage";

function currentRoute(): { page: "home" } | { page: "review"; id: string } {
  const match = window.location.hash.match(/^#\/review\/([0-9a-f]{12})/);
  return match ? { page: "review", id: match[1] } : { page: "home" };
}

export default function App() {
  const [route, setRoute] = useState(currentRoute);

  useEffect(() => {
    const onChange = () => setRoute(currentRoute());
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);

  return (
    <div className="app">
      <header className="topbar">
        <a className="brand" href="#/">
          论文可信性审查 <span>工作台</span>
        </a>
        <nav>
          <a href="#/">新建审查</a>
          <a href="/" target="_blank" rel="noreferrer">
            经典页面
          </a>
        </nav>
      </header>
      {route.page === "home" ? <HomePage /> : <ReviewPage reviewId={route.id} />}
    </div>
  );
}
