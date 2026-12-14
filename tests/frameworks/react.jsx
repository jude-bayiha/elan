import {useState} from "react";
import {hydrateRoot} from "react-dom/client";

function App() {
  const [title, setTitle] = useState("Accueil");
  return <button onClick={async () => setTitle(await window.nextView())}>{title}</button>;
}

hydrateRoot(document.getElementById("app"), <App />);
order.push("app");
