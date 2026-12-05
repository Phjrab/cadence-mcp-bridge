"""Native structural, connectivity, numeric CDF and routing checks for declared schematics."""
# ruff: noqa: E501 -- fixed Cadence SKILL assets are hashed byte for byte.

NUMERIC = r"""procedure(ptDecKey(s)
 prog((i j ch n neg dot digits frac suffix power powers expText)
  unless(stringp(s) && strlen(s)>0 && strlen(s)<=48 return(nil))
  i=1 n=strlen(s) neg=1 dot=nil frac=0 digits="" power=0
  when(member(substring(s 1 1) list("+" "-"))
   when(substring(s 1 1)=="-" neg=-1) i=i + 1)
  while(i<=n && (member(substring(s i 1) list("0" "1" "2" "3" "4" "5" "6" "7" "8" "9")) || substring(s i 1)==".")
   ch=substring(s i 1)
   if(ch=="." then when(dot return(nil)) dot=t
    else digits=strcat(digits ch) when(dot frac=frac + 1)) i=i + 1)
  unless(strlen(digits)>0 return(nil))
  powers=list(list("f" -15) list("p" -12) list("n" -9) list("u" -6) list("m" -3)
    list("k" 3) list("K" 3) list("M" 6) list("G" 9) list("T" 12))
  when(i<=n
   ch=substring(s i 1)
   if(member(ch list("e" "E")) then
    i=i + 1 unless(i<=n return(nil)) j=i
    when(member(substring(s i 1) list("+" "-")) i=i + 1)
    unless(i<=n && n - i<=1 return(nil))
    while(i<=n unless(member(substring(s i 1) list("0" "1" "2" "3" "4" "5" "6" "7" "8" "9")) return(nil)) i=i + 1)
    expText=substring(s j n - j + 1) power=atoi(expText) unless(abs(power)<=30 return(nil))
   else
    unless(i==n && assoc(ch powers) return(nil)) power=cadr(assoc(ch powers))))
  power=power - frac
  while(strlen(digits)>1 && substring(digits 1 1)=="0" digits=substring(digits 2 strlen(digits) - 1))
  when(digits=="0" return(list(1 "0" 0)))
  while(strlen(digits)>1 && substring(digits strlen(digits) 1)=="0"
   digits=substring(digits 1 strlen(digits) - 1) power=power + 1)
  return(list(neg digits power))))
procedure(ptNumericProof()
 m2Require(equal(ptDecKey("500.0m") list(1 "5" -1)))
 m2Require(equal(ptDecKey("4.973p") ptDecKey("4973f")))
 m2Require(equal(ptDecKey("0.9765625u") ptDecKey("976.5625n")))
 m2Require(!equal(ptDecKey("499.9m") ptDecKey("0.5")))
 m2Require(!ptDecKey("1m+1m") && !ptDecKey("1..2") && !ptDecKey("2VV"))
 t)


"""
COMMON = r"""
procedure(pbLibrary()
 let((obj)
  obj=m2Require(ddGetObj("SigmaDeltaADC"))
  m2Require(obj~>readPath=="/home/buet/cds_work/SigmaDeltaADC")
  m2Require(eq(techGetTechFile(obj) techGetTechFile(m2Require(ddGetObj("gpdk090"))))) t))
procedure(pbDutCheck(cv rows ports edges spans dots notes height out)
 let((inst cdf term param link actual point prop)
  printf("PAPER_CHECK_BEGIN|%s|%L|%d|%d\n" cv~>cellName dbIsConnCurrent(cv) length(cv~>terminals) length(ports)) drain(poport) m2Require(dbIsConnCurrent(cv))
  m2Require(length(cv~>terminals)==length(ports))
  foreach(p ports
   term=m2Require(car(setof(e cv~>terminals e~>name==car(p))))
   unless(term~>direction==cadr(p) && term~>net~>name==car(p) printf("PAPER_PORT_MISMATCH|%s|%L|%L|%L\n" car(p) term~>direction cadr(p) term~>net~>name) drain(poport)) m2Require(term~>direction==cadr(p) && term~>net~>name==car(p)) when(out fprintf(out "PORT|%s|%s|%s|%s\n" cv~>cellName term~>name term~>direction term~>net~>name)))
  foreach(row rows
   printf("PAPER_CHECK_INSTANCE|%s\n" car(row)) drain(poport) inst=m2Require(car(setof(e cv~>instances e~>name==car(row))))
   m2Require(inst~>libName==nth(6 row) && inst~>cellName==cadr(row))
   m2Require(equal(inst~>xy nth(2 row)) && inst~>orient==nth(3 row))
   m2Require(length(inst~>instTerms)==length(nth(5 row)))
   when(nth(4 row) cdf=m2Require(cdfGetInstCDF(inst)))
   foreach(kv nth(4 row)
    prop=dbFindProp(inst car(kv)) param=cdfFindParamByName(cdf car(kv)) unless(prop && param && prop~>value==cadr(kv) && param~>value==cadr(kv) printf("PAPER_PROP_MISMATCH|%s|%s|%L|%L|%L\n" car(row) car(kv) prop~>value param~>value cadr(kv)) drain(poport)) m2Property(cv car(row) car(kv) cadr(kv))
    param=m2Require(cdfFindParamByName(cdf car(kv))) m2Require(param~>value==cadr(kv) || (ptDecKey(cadr(kv)) && equal(ptDecKey(param~>value) ptDecKey(cadr(kv))))))
   when(out fprintf(out "INSTANCE|%s|%s|%s|%s|%s|%s|%.12g|%.12g\n" cv~>cellName inst~>name inst~>libName inst~>cellName inst~>viewName inst~>orient xCoord(inst~>xy) yCoord(inst~>xy)) foreach(kv nth(4 row) fprintf(out "PROPERTY|%s|%s|%s|%s|%s\n" cv~>cellName inst~>name car(kv) dbFindProp(inst car(kv))~>value cdfFindParamByName(cdf car(kv))~>value)))
   foreach(kv nth(5 row)
    actual=car(setof(it inst~>instTerms it~>name==car(kv))) unless(actual && actual~>net~>name==cadr(kv) printf("PAPER_NET_MISMATCH|%s|%s|%L|%L\n" car(row) car(kv) actual~>net~>name cadr(kv)) drain(poport)) m2Net(cv car(row) car(kv) cadr(kv))
    term=m2Require(car(setof(e inst~>master~>terminals e~>name==car(kv))))
    point=dbTransformPoint(centerBox(car(car(term~>pins)~>figs)~>bBox) inst~>transform)
    unless(equal(point nth(2 kv)) printf("PAPER_XY_MISMATCH|%s|%s|%L|%L\n" car(row) car(kv) point nth(2 kv)) drain(poport)) m2Require(abs(xCoord(point)-xCoord(nth(2 kv)))<1e-8 && abs(yCoord(point)-yCoord(nth(2 kv)))<1e-8)
    when(out actual=car(setof(it inst~>instTerms it~>name==car(kv))) fprintf(out "TERMINAL|%s|%s|%s|%s\n" cv~>cellName inst~>name actual~>name actual~>net~>name))))
  m2Require(length(setof(i cv~>instances i~>libName!="basic"))==length(rows))
  printf("PAPER_CHECK_GEOMETRY|%s\n" cv~>cellName) drain(poport) rdCheckGeometry(cv spans dots)
  m2Require(length(setof(fig cv~>shapes fig~>layerName=="wire" && fig~>purpose=="label"))==length(setof(edge edges nth(2 edge))))
  foreach(edge edges when(nth(2 edge) rdCheckText(cv nth(2 edge) cadr(edge) nth(3 edge) height)))
  foreach(a notes rdCheckNote(cv car(a) cadr(a) nth(2 a) nth(3 a))) t))
procedure(pbSymbolCheck(cv ports)
 let((term)
  m2Require(length(cv~>terminals)==length(ports))
  foreach(p ports
   term=m2Require(car(setof(e cv~>terminals e~>name==car(p))))
   m2Require(term~>direction==cadr(p))
   m2Require(equal(centerBox(car(car(term~>pins)~>figs)~>bBox) nth(3 p)))) t))
"""
WRITE = r"""
procedure(pbSave(name rows ports edges spans dots notes sy grid height)
 let((cv mv inst pt fig net)
  m2Require(!ddGetObj("SigmaDeltaADC" name))
  cv=m2Require(dbOpenCellViewByType("SigmaDeltaADC" name "schematic" "schematic" "w"))
  foreach(row rows
   mv=m2Require(dbOpenCellViewByType(nth(6 row) cadr(row) "symbol" "" "r"))
   inst=m2Require(dbCreateInst(cv mv car(row) nth(2 row) nth(3 row)))
   foreach(kv nth(4 row) m2Param(inst car(kv) cadr(kv))))
  foreach(p ports m2Port(cv car(p) cadr(p) xCoord(nth(2 p)) yCoord(nth(2 p))))
  foreach(edge edges rdWire(cv car(edge) cadr(edge) grid nth(2 edge) nth(3 edge) height))
  foreach(a notes rdNote(cv car(a) cadr(a) nth(2 a) nth(3 a)))
  m2Require(equal(schCheck(cv) list(0 0)))
  pbDutCheck(cv rows ports edges spans dots notes height nil)
  m2Require(dbSave(cv)) m2Require(dbClose(cv))
  when(sy cv=m2Require(dbOpenCellViewByType("SigmaDeltaADC" name "symbol" "schematicSymbol" "w"))
  m2Require(dbCreateRect(cv list("device" "drawing") sy))
  m2Require(dbCreateLabel(cv list("text" "drawing") list(0 0) name "centerCenter" "R0" "stick" 0.1))
  foreach(p ports
   pt=nth(3 p)
   net=m2Require(dbCreateNet(cv car(p))) m2Require(dbCreateTerm(net car(p) cadr(p)))
   fig=m2Require(dbCreateRect(cv list("pin" "drawing") list(list(xCoord(pt)-0.0625 yCoord(pt)-0.0625) list(xCoord(pt)+0.0625 yCoord(pt)+0.0625))))
   m2Require(dbCreatePin(net fig)))
  pbSymbolCheck(cv ports) m2Require(dbSave(cv)) m2Require(dbClose(cv))) t))
"""
READ = r"""
procedure(pbRead(name rows ports edges spans dots notes sy grid height out)
 let((cv)
  cv=m2Require(dbOpenCellViewByType("SigmaDeltaADC" name "schematic" "" "r"))
  m2Require(cv~>mode=="r") fprintf(out "VIEW|%s|%s\n" cv~>cellName cv~>viewName) pbDutCheck(cv rows ports edges spans dots notes height out) m2Require(dbClose(cv))
  when(sy cv=m2Require(dbOpenCellViewByType("SigmaDeltaADC" name "symbol" "" "r"))
  m2Require(cv~>mode=="r") fprintf(out "VIEW|%s|%s\n" cv~>cellName cv~>viewName) pbSymbolCheck(cv ports) foreach(term cv~>terminals let((pt) pt=centerBox(car(car(term~>pins)~>figs)~>bBox) fprintf(out "SYMBOL_PIN|%s|%s|%s|%.12g|%.12g\n" cv~>cellName term~>name term~>direction xCoord(pt) yCoord(pt)))) m2Require(dbClose(cv))) t))
"""
