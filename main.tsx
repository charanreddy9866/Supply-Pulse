import React from "react";
import ReactDOM from "react-dom/client";
import Dashboard from "./Dashboard";
import Needs from "./Needs";
import "./styles.css";

// Two pages, no router dependency: "/" staff dashboard, "/needs" public donor page.
const Page = location.pathname.startsWith("/needs") ? Needs : Dashboard;

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <Page />
  </React.StrictMode>,
);
