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
