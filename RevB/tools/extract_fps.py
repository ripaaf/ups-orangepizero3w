import pcbnew, sys, os
b = pcbnew.LoadBoard(sys.argv[1]); out = sys.argv[2]
want = {"U1":"MAX17048G_T10_SON8_2x2","U2":"BQ25895RTW_WQFN24_4x4","U3":"STUSB4500L_QFN24_4x4","U5":"TPS61088RHL_VQFN20","U6":"TPS259470ARPW_VQFN10","Q1":"STL9P3LLH6_PowerFLAT3.3","D1":"ESDA25P35-1U1M","D3":"ESDA7P120-1U1M","L1":"IHLP2525CZ_6.86x6.47","L2":"Coilcraft_XGL6030","SW1":"Omron_B3U-1000P"}
io = pcbnew.PCB_IO_MGR.PluginFind(pcbnew.PCB_IO_MGR.KICAD_SEXP)
for ref, name in want.items():
    f = b.FindFootprintByReference(ref)
    g = pcbnew.FOOTPRINT(f)
    g.SetPosition(pcbnew.VECTOR2I(0,0)); 
    if g.GetOrientationDegrees()!=0: g.SetOrientationDegrees(0)
    for p in g.Pads(): p.SetNetCode(0)
    g.SetFPID(pcbnew.LIB_ID("UPS_RevB", name))
    g.Reference().SetText("REF**"); g.Value().SetText(name)
    io.FootprintSave(out, g)
    print(ref, name, f.GetFPID().GetUniStringLibId(), "pads", sorted(set(p.GetNumber() for p in g.Pads())), [m.m_Filename for m in g.Models()])
