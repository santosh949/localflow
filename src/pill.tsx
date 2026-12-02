import React from "react";
import ReactDOM from "react-dom/client";
import { Pill } from "./components/Pill";
import "./styles.css";

ReactDOM.createRoot(document.getElementById("pill-root")!).render(
  <React.StrictMode>
    <Pill />
  </React.StrictMode>
);
