// Only data trees compiled from verified report blocks cross the Qt boundary.
import {TAGS} from "./tags.mjs";
import {esc} from "./html.mjs";
import {expandFlow} from "./flow.mjs";

export function render(rows, title, unit, kind = "bars") {
    const ctx = {errors: [], warnings: [], where: () => "report"};
    let svg;
    if (kind === "flow" || kind === "replay") {
        const children = [];
        for (let i = 0; i < rows.length; ++i) {
            const step = kind === "replay" ? {"data-s": String(i+1)} : {};
            const pair = Math.floor(i/2);
            const col = (pair%2 ? 1-i%2 : i%2) + 1;
            const label = rows[i][0];
            const cells = s => Array.from(s).reduce((w,c) => w + (c.codePointAt(0)>255 ? 2 : 1),0);
            const width = cells(label);
            let split = label.length;
            if (width > 16) {
                let best = Infinity;
                for (let k = 1; k < label.length; k++) {
                    const a = cells(label.slice(0,k)), b = width-a;
                    const cost = Math.abs(a-b) + (/\s/.test(label[k]) ? 0 : 4);
                    if (a <= 16 && b <= 16 && cost <= best) { best = cost; split = k; }
                }
            }
            children.push({name:"ve-node", attrs:{id:String(i),at:col+" "+(pair+1),sub:label.slice(split),...step},
                           children:[{text:esc(label.slice(0,split))}]});
            if (i) children.push({name:"ve-edge",attrs:{from:String(i-1),to:String(i),...step},children:[]});
        }
        svg = expandFlow({attrs:{label:title},children},{...ctx,root:"",models:false,page:true,
            ref: k => k.attrs["data-s"] ? ' data-s="'+k.attrs["data-s"]+'"' : ""});
    } else {
        const children = rows.map(([name, value]) => ({
            name: "ve-bar", attrs: {value}, children: [{text: esc(name)}],
        }));
        const name = "ve-"+kind;
        svg = TAGS[name]({name,attrs:{label:title,unit,value:rows[0][1]},children},ctx);
    }
    return ctx.errors.length ? "" : svg;
}
