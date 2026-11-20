// Installed libraries and the library links of a project: which libraries
// Altium has installed, which library each placed part's symbol and
// footprint come from, and which library the board's footprints name.

// The installed library whose path matches Path (case and slash style
// ignored), or '' when none does
function InstalledLibraryMatch(Path: String): String;
var
    IntMan : IIntegratedLibraryManager;
    I      : Integer;
begin
    Result := '';
    IntMan := IntegratedLibraryManager;
    if IntMan = Nil then Exit;
    for I := 0 to IntMan.InstalledLibraryCount - 1 do
        if SameText(NormalizePath(IntMan.InstalledLibraryPath(I)), NormalizePath(Path)) then
        begin
            Result := IntMan.InstalledLibraryPath(I);
            Exit;
        end;
end;

// Every installed library, in Altium's order. Symbol and integrated
// libraries also report how many components they hold (the library manager
// does not count footprint libraries).
function GetInstalledLibraries(ROOT_DIR: String): String;
var
    IntMan      : IIntegratedLibraryManager;
    I           : Integer;
    Path, Ext   : String;
    Items       : TStringList;
    Props       : TStringList;
    ResultProps : TStringList;
    OutputLines : TStringList;
begin
    IntMan := IntegratedLibraryManager;
    if IntMan = Nil then
    begin
        Result := 'ERROR: Altium''s integrated library manager is not available';
        Exit;
    end;
    Items := TStringList.Create;
    ResultProps := TStringList.Create;
    try
        for I := 0 to IntMan.InstalledLibraryCount - 1 do
        begin
            Path := IntMan.InstalledLibraryPath(I);
            Ext := LowerCase(ExtractFileExt(Path));
            Props := TStringList.Create;
            try
                AddJSONProperty(Props, 'path', Path);
                AddJSONBoolean(Props, 'exists', FileExists(Path));
                if FileExists(Path) and ((Ext = '.schlib') or (Ext = '.intlib')) then
                    AddJSONInteger(Props, 'components', IntMan.GetComponentCount(Path));
                Items.Add(BuildJSONObject(Props, 1));
            finally
                Props.Free;
            end;
        end;
        AddJSONInteger(ResultProps, 'count', Items.Count);
        ResultProps.Add(BuildJSONArray(Items, 'libraries'));
        OutputLines := TStringList.Create;
        try
            OutputLines.Text := BuildJSONObject(ResultProps);
            Result := WriteJSONToFile(OutputLines, ROOT_DIR + 'temp_libraries.json');
        finally
            OutputLines.Free;
        end;
    finally
        Items.Free;
        ResultProps.Free;
    end;
end;

// Install (Install = True) or uninstall the library at Path. Installing a
// library that is installed already, or uninstalling one that is not, changes
// nothing and says so.
function SetLibraryInstalled(ROOT_DIR: String; Path: String; Install: Boolean): String;
var
    IntMan      : IIntegratedLibraryManager;
    Existing    : String;
    Changed     : Boolean;
    ResultProps : TStringList;
    OutputLines : TStringList;
begin
    IntMan := IntegratedLibraryManager;
    if IntMan = Nil then
    begin
        Result := 'ERROR: Altium''s integrated library manager is not available';
        Exit;
    end;
    if Path = '' then
    begin
        Result := 'ERROR: a library path is needed';
        Exit;
    end;
    Existing := InstalledLibraryMatch(Path);
    Changed := False;
    if Install then
    begin
        if not FileExists(Path) then
        begin
            Result := 'ERROR: Library not found: ' + Path;
            Exit;
        end;
        if Existing = '' then
        begin
            IntMan.InstallLibrary(Path);
            Changed := True;
        end;
    end
    else if Existing <> '' then
    begin
        IntMan.UnInstallLibrary(Existing);
        Changed := True;
    end;

    ResultProps := TStringList.Create;
    try
        AddJSONProperty(ResultProps, 'path', Path);
        AddJSONBoolean(ResultProps, 'changed', Changed);
        AddJSONBoolean(ResultProps, 'installed', InstalledLibraryMatch(Path) <> '');
        AddJSONInteger(ResultProps, 'installed_count', IntMan.InstalledLibraryCount);
        OutputLines := TStringList.Create;
        try
            OutputLines.Text := BuildJSONObject(ResultProps);
            Result := WriteJSONToFile(OutputLines, ROOT_DIR + 'temp_library_install.json');
        finally
            OutputLines.Free;
        end;
    finally
        ResultProps.Free;
    end;
end;

// The library links of every component of the compiled project (physical
// designators, so each channel of a multi-channel design is listed), and, if
// the project's board is open in Altium, the footprint library each board
// component names. footprint_found_in is the installed library Altium takes
// the footprint from, '' when it finds none.
function GetLibraryLinks(ROOT_DIR: String; ProjectPath: String): String;
var
    Project     : IProject;
    Flat        : IDocument;
    Comp        : IComponent;
    Impl        : IComponentImplementation;
    Board       : IPCB_Board;
    Iter        : IPCB_BoardIterator;
    PcbComp     : IPCB_Component;
    I           : Integer;
    Err         : String;
    FoundIn     : String;
    FullPath    : String;
    Location    : String;
    PcbPath     : String;
    CompArray   : TStringList;
    PcbArray    : TStringList;
    Props       : TStringList;
    ResultProps : TStringList;
    OutputLines : TStringList;
begin
    Project := TargetProject(ProjectPath, Err);
    if Project = Nil then
    begin
        Result := 'ERROR: ' + Err;
        Exit;
    end;
    Project.DM_Compile;
    Flat := Project.DM_DocumentFlattened;
    if Flat = Nil then
    begin
        Result := 'ERROR: Project could not be compiled (no flattened document)';
        Exit;
    end;

    CompArray := TStringList.Create;
    PcbArray := TStringList.Create;
    ResultProps := TStringList.Create;
    try
        for I := 0 to Flat.DM_ComponentCount - 1 do
        begin
            Comp := Flat.DM_Components(I);
            Location := '';
            FullPath := '';
            FoundIn := '';
            Props := TStringList.Create;
            try
                AddJSONProperty(Props, 'designator', Comp.DM_PhysicalDesignator);
                AddJSONProperty(Props, 'logical_designator', Comp.DM_LogicalDesignator);
                AddJSONProperty(Props, 'sheet', ExtractFileName(Comp.DM_OwnerDocumentFullPath));
                AddJSONProperty(Props, 'library_reference', Comp.DM_LibraryReference);
                AddJSONProperty(Props, 'symbol_library', Comp.DM_SourceLibraryName);
                Impl := Comp.DM_CurrentImplementation('PCBLIB');
                if Impl <> Nil then
                begin
                    AddJSONProperty(Props, 'footprint', Impl.DM_ModelName);
                    if Impl.DM_DatafileCount > 0 then
                    begin
                        Location := Impl.DM_DatafileLocation(0);
                        FullPath := Impl.DM_DatafileFullPath(0, Impl.DM_ModelName, 'PCBLIB', FoundIn);
                    end;
                end
                else
                    AddJSONProperty(Props, 'footprint', '');
                AddJSONProperty(Props, 'footprint_path', Location);
                AddJSONProperty(Props, 'footprint_found_in', FullPath);
                CompArray.Add(BuildJSONObject(Props, 2));
            finally
                Props.Free;
            end;
        end;

        PcbPath := '';
        for I := 0 to Project.DM_LogicalDocumentCount - 1 do
            if Project.DM_LogicalDocuments(I).DM_DocumentKind = 'PCB' then
                PcbPath := Project.DM_LogicalDocuments(I).DM_FullPath;
        Board := Nil;
        if PcbPath <> '' then
            Board := PCBServer.GetPCBBoardByPath(PcbPath);
        if Board <> Nil then
        begin
            Iter := Board.BoardIterator_Create;
            Iter.AddFilter_ObjectSet(MkSet(eComponentObject));
            Iter.AddFilter_LayerSet(AllLayers);
            PcbComp := Iter.FirstPCBObject;
            while PcbComp <> Nil do
            begin
                Props := TStringList.Create;
                try
                    AddJSONProperty(Props, 'designator', PcbComp.Name.Text);
                    AddJSONProperty(Props, 'footprint', PcbComp.Pattern);
                    AddJSONProperty(Props, 'footprint_library', PcbComp.SourceFootprintLibrary);
                    PcbArray.Add(BuildJSONObject(Props, 2));
                finally
                    Props.Free;
                end;
                PcbComp := Iter.NextPCBObject;
            end;
            Board.BoardIterator_Destroy(Iter);
        end;

        AddJSONProperty(ResultProps, 'project_path', Project.DM_ProjectFullPath);
        AddProjectSheetStatus(Project, ResultProps);
        AddJSONProperty(ResultProps, 'pcb_path', PcbPath);
        AddJSONBoolean(ResultProps, 'pcb_open', Board <> Nil);
        ResultProps.Add(BuildJSONArray(CompArray, 'components', 1));
        ResultProps.Add(BuildJSONArray(PcbArray, 'pcb_components', 1));
        OutputLines := TStringList.Create;
        try
            OutputLines.Text := BuildJSONObject(ResultProps);
            Result := WriteJSONToFile(OutputLines, ROOT_DIR + 'temp_library_links.json');
        finally
            OutputLines.Free;
        end;
    finally
        CompArray.Free;
        PcbArray.Free;
        ResultProps.Free;
    end;
end;
