import React from "react";
import { createRoot } from "react-dom/client";
import App from "./ui/App.jsx";
import Companion from "./ui/Companion.jsx";
import "./ui/styles.css";

const isCompanion = window.location.hash.includes("/companion");
if (isCompanion) document.documentElement.style.background = "transparent";
if (isCompanion) document.body.style.background = "transparent";

createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    {isCompanion ? <Companion /> : <App />}
  </React.StrictMode>
);
