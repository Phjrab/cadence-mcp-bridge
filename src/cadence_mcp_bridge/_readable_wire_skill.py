"""Fixed SKILL fragments for live symbol and independently reopened wire checks."""

PRELUDE = """
procedure(rdContact(inst name point)
 let((term figs)
  term=m2Require(car(setof(e inst~>master~>terminals e~>name==name)))
  m2Require(length(term~>pins)==1)
  figs=car(term~>pins)~>figs
  m2Require(and(length(figs)==1 equal(centerBox(car(figs)~>bBox) point)))))
procedure(rdWire(cv a b step name justify height)
 let((edges)
  edges=m2Require(schCreateWire(cv "draw" "full" list(a b) step step 0))
  m2Require(length(edges)==1)
  when(name
   m2Require(schCreateWireLabel(cv car(edges) b name justify "R0" "stick" height nil))) t))
procedure(rdSpan(net a b)
 let((x y u v)
  x=xCoord(a) y=yCoord(a) u=xCoord(b) v=yCoord(b)
  unless(net && ((x==u && y!=v) || (x!=u && y==v))
    error("READABLE_NON_MANHATTAN_OR_UNNAMED|%L|%L|%L" net a b))
  if(x==u then list(net 1 x min(y v) max(y v))
          else list(net 0 y min(x u) max(x u)))))
procedure(rdSpanLess(a b)
 cond((car(a)!=car(b) alphalessp(car(a) car(b)))
      (cadr(a)!=cadr(b) cadr(a)<cadr(b))
      (caddr(a)!=caddr(b) caddr(a)<caddr(b))
      (nth(3 a)!=nth(3 b) nth(3 a)<nth(3 b))
      (t nth(4 a)<nth(4 b))))
procedure(rdMerge(rows)
 let((prev result)
  foreach(row sort(rows 'rdSpanLess)
   if(prev && car(prev)==car(row) && cadr(prev)==cadr(row) && caddr(prev)==caddr(row) &&
        nth(3 row)<=nth(4 prev) then
    unless(nth(3 row)==nth(4 prev) error("READABLE_OVERLAPPING_WIRES|%L|%L" prev row))
    prev=list(car(prev) cadr(prev) caddr(prev) nth(3 prev) nth(4 row))
   else
    when(prev result=cons(prev result))
    prev=row))
  when(prev result=cons(prev result))
  reverse(result)))
procedure(rdCheckGeometry(cv expected junctions)
 let((actual points net dots center)
  foreach(fig cv~>shapes
   when(fig~>layerName=="wire" && fig~>purpose=="drawing"
    cond(
     (fig~>objType=="ellipse"
      center=centerBox(fig~>bBox)
      unless(member(center junctions) && !member(center dots)
        error("READABLE_JUNCTION_EXTRA|%L" center))
      dots=cons(center dots))
     (member(fig~>objType '("line" "path"))
      points=fig~>points net=fig~>net~>name
      unless(length(points)>=2 error("READABLE_WIRE_EMPTY"))
      while(cdr(points)
       actual=cons(rdSpan(net car(points) cadr(points)) actual)
       points=cdr(points)))
     (t error("READABLE_WIRE_KIND|%L" fig~>objType)))))
  unless(length(dots)==length(junctions)
    error("READABLE_JUNCTION_MISSING|%L" car(setof(p junctions !member(p dots)))))
  actual=rdMerge(actual) expected=rdMerge(expected)
  unless(equal(actual expected)
   error("READABLE_WIRE_COVERAGE|expectedOnly:%L|actualOnly:%L"
    car(setof(r expected !member(r actual))) car(setof(r actual !member(r expected)))))
  t))
procedure(rdCheckText(cv net point justify height)
 unless(length(setof(e cv~>shapes e~>objType=="label" && e~>layerName=="wire" &&
    e~>purpose=="label" && e~>theLabel==net && e~>net~>name==net &&
    e~>parent~>net~>name==net &&
    equal(e~>xy point) && e~>justify==justify && e~>height==height))==1
    error("READABLE_LABEL|%L|%L|%L|%L" net point justify height)) t)
"""

MIRRORED_CONTACTS = """
procedure(rdWorldBounds(inst expected)
 let((actual a b epsilon)
  actual=dbTransformBBox(inst~>master~>bBox inst~>transform)
  epsilon=1.0e-9
  foreach(pair list(list(lowerLeft(actual) lowerLeft(expected))
                    list(upperRight(actual) upperRight(expected)))
   a=car(pair) b=cadr(pair)
   unless(abs(xCoord(a)-xCoord(b))<=epsilon && abs(yCoord(a)-yCoord(b))<=epsilon
     error("READABLE_WORLD_BOUNDS|%s|%s|%L|%L" inst~>name inst~>orient actual expected)))
  t))
procedure(rdWorldContact(inst name expected)
 let((term point)
  term=m2Require(car(setof(e inst~>master~>terminals e~>name==name)))
  point=centerBox(car(car(term~>pins)~>figs)~>bBox)
  unless(equal(dbTransformPoint(point inst~>transform) expected)
    error("READABLE_WORLD_CONTACT|%s|%s|%L|%L" inst~>name name
          dbTransformPoint(point inst~>transform) expected)) t))
procedure(m2BlockInstanceMirrored(cv name library cell x y terms)
 let((inst)
  inst=m2Require(car(setof(entry cv~>instances entry~>name==name)))
  m2Require(and(inst~>libName==library inst~>cellName==cell inst~>viewName=="symbol"
                inst~>orient=="MY" length(inst~>instTerms)==terms))
  m2BlockPoint(inst~>xy x y)
  inst))
"""

ANNOTATIONS = """
procedure(rdPropertyText(cdf key)
 let((p value)
  p=m2Require(cdfFindParamByName(cdf key))
  value=p~>value
  if(stringp(value) then value else sprintf(nil "%L" value))))
procedure(rdNoteText(cv kind name)
 let((inst cdf value)
  if(kind=="dimensions" then
   inst=m2Require(car(setof(i cv~>instances i~>name==name)))
   cdf=m2Require(cdfGetInstCDF(inst))
   value=sprintf(nil "W/L %s/%s m%s f%s" rdPropertyText(cdf "w") rdPropertyText(cdf "l")
       rdPropertyText(cdf "m") rdPropertyText(cdf "fingers"))
   m2Require(strlen(value)<=24)
   value
  else name)))
procedure(rdNote(cv kind name xy height)
 let((label)
  label=m2Require(dbCreateLabel(cv list("text" "drawing") xy rdNoteText(cv kind name)
            "lowerLeft" "R0" "stick" height))
  m2Require(dbReplaceProp(label "readableNoteRole" "string" kind))
  t))
procedure(rdCheckNote(cv kind name xy height)
 let((expected)
  expected=rdNoteText(cv kind name)
  unless(length(setof(e cv~>shapes e~>objType=="label" && e~>layerName=="text" &&
   e~>purpose=="drawing" && e~>readableNoteRole==kind && e~>theLabel==expected &&
   e~>orient=="R0" && e~>justify=="lowerLeft" && e~>height==height && equal(e~>xy xy)))==1
   error("READABLE_NOTE|%L|%L|%L" kind name xy))
  t))
"""
