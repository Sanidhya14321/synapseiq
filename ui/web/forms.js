import {esc, icon, word} from "./ui.js";

function field(name,schema,prefix="") {
  const key=prefix+name, label=esc(word(name)), id=`field-${key.replace(/[^a-z0-9-]/gi,"-")}`;
  if(schema.const!==undefined||name==="approval_id")return "";
  if(schema.type==="object")return `<fieldset><legend>${label}</legend>${Object.entries(schema.properties||{}).map(([n,s])=>field(n,s,`${key}.`)).join("")}</fieldset>`;
  if(schema.enum?.length)return `<label for="${esc(id)}">${label}<select id="${esc(id)}" name="${esc(key)}" aria-label="${label}"><option value="">Choose ${label.toLowerCase()}</option>${schema.enum.map(v=>`<option value="${esc(v)}">${esc(v)}</option>`).join("")}</select></label>`;
  if(schema.type==="array")return `<label for="${esc(id)}">${label}<textarea id="${esc(id)}" name="${esc(key)}" rows="4" placeholder="[ ]"></textarea><small>JSON array.</small></label>`;
  if(name==="sql")return `<label for="${esc(id)}">SQL<textarea id="${esc(id)}" name="${esc(key)}" rows="7" maxlength="3800" placeholder="SELECT …" spellcheck="false"></textarea></label>`;
  if(schema.type==="boolean")return `<label for="${esc(id)}">${label}<select id="${esc(id)}" name="${esc(key)}" aria-label="${label}"><option value="">Choose…</option><option value="true">Yes</option><option value="false">No</option></select></label>`;
  const isNumeric=["integer","number"].includes(schema.type);
  return `<label for="${esc(id)}">${label}<input id="${esc(id)}" name="${esc(key)}" ${isNumeric?`type="number" step="${schema.type==="integer"?"1":"any"}" ${schema.minimum!==undefined?`min="${schema.minimum}"`:""} ${schema.maximum!==undefined?`max="${schema.maximum}"`:""}`:`type="text" ${schema.maxLength?`maxlength="${schema.maxLength}"`:""}`}></label>`;
}
export function toolShape(tool,index) {
  const root=tool.inputSchema, variant=root.oneOf?.[index];
  if(variant?.properties)return variant;
  if(variant?.required)return {...root,required:variant.required,properties:Object.fromEntries(Object.entries(root.properties).filter(([key])=>variant.required.includes(key)))};
  return root;
}
export function toolForm(tool,index=0) {
  const choices=tool.inputSchema.oneOf||[];
  const shape=toolShape(tool,index);
  const fields=Object.entries(shape.properties||{}).map(([key,schema])=>{
    if(key==="rows"&&schema.items?.properties) return `<fieldset><legend>Model inputs</legend>${Object.entries(schema.items.properties).map(([k,v])=>field(k,v,"row.")).join("")}<details><summary>Enter multiple records</summary>${field("rows",schema)}</details></fieldset>`;
    return field(key,schema);
  }).join("");
  const selection=choices.length>1?`<label>Operation<select id="tool-variant" aria-label="Operation">${choices.map((c,i)=>`<option value="${i}" ${i===index?"selected":""}>${esc(word(c.properties?.operation?.const||c.required?.join(", ")||`Option ${i+1}`))}</option>`).join("")}</select></label>`:"";
  return `<p class="muted">${esc(tool.description)}</p><form id="tool-form" class="dialog-form">${selection}${fields}<p class="form-error" role="alert"></p><div class="dialog-actions"><button class="btn primary" type="submit">${icon("bolt",16)}<span>Run operation</span></button></div></form>`;
}
export function schemaValues(schema,data,prefix="") {
  const values={};
  for(const [key,field] of Object.entries(schema.properties||{})){
    if(key==="approval_id")continue;
    const name=prefix+key;
    if(field.const!==undefined){values[key]=field.const;continue;}
    if(field.type==="object"){values[key]=schemaValues(field,data,`${name}.`);continue;}
    const raw=data.get(name);
    if(key==="rows"&&field.items?.properties&&!raw){
      if([...data.entries()].some(([k,v])=>k.startsWith("row.")&&v))values.rows=[schemaValues(field.items,data,"row.")];
    }else if(raw!==null&&raw!==""){
      values[key]=field.type==="array"?JSON.parse(raw):["integer","number"].includes(field.type)?Number(raw):field.type==="boolean"?raw==="true":raw;
    }
  }
  for(const key of schema.required||[])if(!(key in values))throw new Error(`Enter ${word(key).toLowerCase()}.`);
  return values;
}
