// Expose only the upstream bar-chart primitive. No model HTML, scripts or file paths.
import {TAGS} from "./tags.mjs";
import {esc} from "./html.mjs";

export function render(rows, title, unit) {
    const ctx = {errors: [], warnings: [], where: () => "report"};
    const children = rows.map(([name, value]) => ({
        name: "ve-bar", attrs: {value}, children: [{text: esc(name)}],
    }));
    const svg = TAGS["ve-bars"]({attrs: {label: title, unit}, children}, ctx);
    return ctx.errors.length ? "" : svg;
}
