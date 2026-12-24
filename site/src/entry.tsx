import { flushSync } from "react-dom"
import { createRoot } from "react-dom/client"
import { Home } from "./Home"

// Replaces the prerendered copy in one step, so nothing has to match it.
flushSync(() => createRoot(document.getElementById("root")!).render(<Home/>))
