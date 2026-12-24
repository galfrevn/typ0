import { renderToStaticMarkup } from "react-dom/server"
import { Home } from "./Home"

export const html = () => renderToStaticMarkup(<div className="prerendered"><Home/></div>)
