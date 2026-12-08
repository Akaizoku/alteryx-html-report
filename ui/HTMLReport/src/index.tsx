import React, { useContext, useMemo, useState } from 'react';
import ReactDOM from 'react-dom';
import {
  Accordion,
  AccordionDetails,
  AccordionSummary,
  AyxAppWrapper,
  Box,
  Button,
  Checkbox,
  Container,
  FormControlLabel,
  Grid,
  IconButton,
  InputAdornment,
  MenuItem,
  TextField,
  Typography
} from '@alteryx/ui';
import { ChevronDown, File, Folder, X } from '@alteryx/icons';
import { Context as UiSdkContext, DesignerApi, JsEvent } from '@alteryx/react-comms';

interface IncomingField {
  name: string;
  type?: string;
}

const BRAND = {
  snow: '#FFFFFF',
  dove: '#F0F0F0',
  slate: '#1E1E1E',
  ocean: '#006FE5',
  sunrise: 'linear-gradient(45deg, #FFC500 0%, #F569FF 100%)',
  fontFamily: 'Inter, Arial, sans-serif'
};

const HTML_FILE_FILTERS = 'HTML files (*.html;*.htm)|*.html;*.htm;';
const HTML_EXTENSION_PATTERN = /\.html?$/i;
const URL_SCHEME_PATTERN = /^(?:[a-z][a-z0-9+.-]*:\/\/|data:)/i;
const DEFAULT_PLACEHOLDER = '{{JSON_DATA}}';
const DEFAULT_TITLE = 'HTML Report';

const extractTextValue = (value: unknown): string => {
  if (typeof value === 'object' && value !== null && '#text' in value) {
    return String((value as { '#text'?: unknown })['#text'] || '');
  }
  return typeof value === 'string' ? value : '';
};

const extractBoolValue = (value: unknown): boolean => {
  if (typeof value === 'boolean') {
    return value;
  }
  const text = extractTextValue(value).trim().toLowerCase();
  return text === 'true' || text === '1';
};

const normalizePath = (value: string): string => {
  const trimmed = value.trim();
  if (
    trimmed.length >= 2 &&
    ((trimmed.startsWith('"') && trimmed.endsWith('"')) ||
      (trimmed.startsWith("'") && trimmed.endsWith("'")))
  ) {
    return trimmed.slice(1, -1).trim();
  }
  return trimmed;
};

const extractIncomingFields = (meta: unknown): IncomingField[] => {
  if (!meta || typeof meta !== 'object') {
    return [];
  }

  const fieldsRoot = (meta as { fields?: unknown }).fields;
  if (!Array.isArray(fieldsRoot) || fieldsRoot.length === 0) {
    return [];
  }

  const firstAnchor = fieldsRoot[0];
  let rawFields: unknown[] = [];
  if (Array.isArray(firstAnchor) && firstAnchor.length > 0) {
    const firstConn = firstAnchor[0] as { fields?: unknown };
    if (Array.isArray(firstConn?.fields)) {
      rawFields = firstConn.fields;
    }
  } else if (
    firstAnchor &&
    typeof firstAnchor === 'object' &&
    'fields' in firstAnchor &&
    Array.isArray((firstAnchor as { fields?: unknown }).fields)
  ) {
    rawFields = (firstAnchor as { fields: unknown[] }).fields;
  } else if (
    firstAnchor &&
    typeof firstAnchor === 'object' &&
    'name' in firstAnchor
  ) {
    rawFields = fieldsRoot;
  }

  return rawFields
    .filter(
      (item): item is IncomingField =>
        Boolean(item) &&
        typeof item === 'object' &&
        typeof (item as { name?: unknown }).name === 'string'
    )
    .map(item => ({ name: item.name, type: item.type }));
};

const App = () => {
  const [model, handleUpdateModel] = useContext(UiSdkContext);
  const [templateBrowseError, setTemplateBrowseError] = useState('');
  const [outputBrowseError, setOutputBrowseError] = useState('');
  const [advancedOpen, setAdvancedOpen] = useState(false);

  const incomingFields = useMemo(
    () => extractIncomingFields(model.Meta),
    [model.Meta]
  );
  const hasIncomingConnection = incomingFields.length > 0;

  const cfg = model.Configuration || {};
  const templatePath = extractTextValue(cfg.TemplatePath);
  const outputPath = extractTextValue(cfg.OutputPath);
  const reportTitle = extractTextValue(cfg.ReportTitle);
  const placeholderToken = extractTextValue(cfg.PlaceholderToken) || DEFAULT_PLACEHOLDER;
  const groupField = extractTextValue(cfg.GroupField);
  const prettyJson = extractBoolValue(cfg.PrettyJson);

  const rawMode = extractTextValue(cfg.ReportMode).toLowerCase();
  const reportMode: 'template' | 'builtin' =
    rawMode === 'template' || rawMode === 'builtin'
      ? rawMode
      : templatePath
      ? 'template'
      : 'builtin';

  const normalizedTemplate = normalizePath(templatePath);
  const templateIsUrl = Boolean(
    normalizedTemplate && URL_SCHEME_PATTERN.test(normalizedTemplate)
  );
  const templateBadExt = Boolean(
    normalizedTemplate && !templateIsUrl && !HTML_EXTENSION_PATTERN.test(normalizedTemplate)
  );

  const normalizedOutput = normalizePath(outputPath);
  const outputIsUrl = Boolean(
    normalizedOutput && URL_SCHEME_PATTERN.test(normalizedOutput)
  );
  const outputBadExt = Boolean(
    normalizedOutput && !outputIsUrl && !HTML_EXTENSION_PATTERN.test(normalizedOutput)
  );

  const groupFieldMissing = Boolean(
    hasIncomingConnection &&
      groupField &&
      !incomingFields.some(field => field.name === groupField)
  );

  const updateConfig = (patch: Record<string, string | boolean>) => {
    setTemplateBrowseError('');
    setOutputBrowseError('');
    handleUpdateModel({
      ...model,
      Configuration: {
        ...model.Configuration,
        ...patch
      }
    });
  };

  const handleBrowseTemplate = async () => {
    setTemplateBrowseError('');
    try {
      const selected = await JsEvent('FileBrowse', {
        fileTypeFilters: HTML_FILE_FILTERS
      });
      if (typeof selected === 'string' && selected) {
        updateConfig({ TemplatePath: selected, ReportMode: 'template' });
      }
    } catch {
      setTemplateBrowseError(
        'Designer could not open the file browser. Enter a local .html template path instead.'
      );
    }
  };

  const handleBrowseOutput = async () => {
    setOutputBrowseError('');
    try {
      const selected = await JsEvent('FileBrowse', {
        fileTypeFilters: HTML_FILE_FILTERS,
        saveMode: true
      });
      if (typeof selected === 'string' && selected) {
        updateConfig({ OutputPath: selected });
      }
    } catch {
      setOutputBrowseError(
        'Designer could not open the save dialog. Enter a local .html output path instead.'
      );
    }
  };

  return (
    <Box
      style={{
        backgroundColor: BRAND.snow,
        color: BRAND.slate,
        fontFamily: BRAND.fontFamily,
        minHeight: '100vh'
      }}
    >
      <Box style={{ background: BRAND.sunrise, height: 4, width: '100%' }} />
      <Container style={{ paddingTop: 24, paddingBottom: 24 }}>
        <Grid container spacing={3}>
          <Grid item xs={12}>
            <Typography
              style={{
                color: BRAND.ocean,
                fontFamily: BRAND.fontFamily,
                fontSize: 11,
                fontWeight: 700,
                letterSpacing: '0.08em',
                marginBottom: 4,
                textTransform: 'uppercase'
              }}
              variant="overline"
            >
              Laboratory
            </Typography>
            <Typography
              style={{
                color: BRAND.slate,
                fontFamily: BRAND.fontFamily,
                fontWeight: 700,
                marginBottom: 8
              }}
              variant="h2"
            >
              HTML Report
            </Typography>
            <Typography
              style={{
                color: BRAND.slate,
                fontFamily: BRAND.fontFamily
              }}
              variant="body1"
            >
              Serialise any incoming data stream to safe, type-aware JSON and build
              interactive offline HTML reports using a custom template or the built-in
              Alteryx report.
            </Typography>
          </Grid>

          <Grid item xs={12}>
            <TextField
              fullWidth
              helperText={
                reportMode === 'template'
                  ? 'Inject serialised JSON into your own HTML report shell.'
                  : 'Generate a self-contained and interactive Alteryx-branded HTML report.'
              }
              id="html-report-mode"
              label="Report mode"
              onChange={event =>
                updateConfig({ ReportMode: event.target.value })
              }
              select
              value={reportMode}
            >
              <MenuItem value="template">Custom HTML template</MenuItem>
              <MenuItem value="builtin">Built-in interactive report</MenuItem>
            </TextField>
          </Grid>

          {reportMode === 'template' && (
            <Grid item xs={12}>
              <Grid alignItems="flex-start" container spacing={2}>
                <Grid item xs>
                  <TextField
                    error={
                      templateIsUrl || templateBadExt || Boolean(templateBrowseError)
                    }
                    fullWidth
                    helperText={
                      templateBrowseError ||
                      (templateIsUrl
                        ? 'URLs are not supported. Select a local .html or .htm template.'
                        : templateBadExt
                        ? 'Choose a file ending in .html or .htm.'
                        : 'Relative paths resolve against the working directory.')
                    }
                    id="html-report-template-path"
                    label="HTML template file"
                    placeholder="e.g. data\template\report_shell.html"
                    InputProps={{
                      startAdornment: (
                        <InputAdornment position="start">
                          <File />
                        </InputAdornment>
                      ),
                      endAdornment: templatePath ? (
                        <InputAdornment position="end">
                          <IconButton
                            aria-label="Clear template file"
                            onClick={() => updateConfig({ TemplatePath: '' })}
                            size="small"
                          >
                            <X />
                          </IconButton>
                        </InputAdornment>
                      ) : undefined
                    }}
                    onChange={event =>
                      updateConfig({ TemplatePath: event.target.value })
                    }
                    value={templatePath}
                  />
                </Grid>
                <Grid item style={{ paddingTop: 16 }}>
                  <Button
                    aria-label="Browse for an HTML template file"
                    color="primary"
                    onClick={handleBrowseTemplate}
                    style={{
                      backgroundColor: BRAND.ocean,
                      color: BRAND.snow,
                      fontFamily: BRAND.fontFamily,
                      fontWeight: 600
                    }}
                    variant="contained"
                  >
                    <Box component="span" display="inline-flex" marginRight={1}>
                      <Folder />
                    </Box>
                    Browse
                  </Button>
                </Grid>
              </Grid>
            </Grid>
          )}

          <Grid item xs={12}>
            <Grid alignItems="flex-start" container spacing={2}>
              <Grid item xs>
                <TextField
                  error={outputIsUrl || outputBadExt || Boolean(outputBrowseError)}
                  fullWidth
                  helperText={
                    outputBrowseError ||
                    (outputIsUrl ? (
                      'URLs are not supported. Enter a local .html output path.'
                    ) : outputBadExt ? (
                      'Output path must end with .html or .htm.'
                    ) : (
                      <>
                        Missing parent folders are created automatically.
                        <br />
                        Use {'{group}'} when splitting by group.
                      </>
                    ))
                  }
                  id="html-report-output-path"
                  label="Output HTML report file"
                  placeholder="e.g. output\Executive_Report.html"
                  InputProps={{
                    startAdornment: (
                      <InputAdornment position="start">
                        <File />
                      </InputAdornment>
                    ),
                    endAdornment: outputPath ? (
                      <InputAdornment position="end">
                        <IconButton
                          aria-label="Clear output path"
                          onClick={() => updateConfig({ OutputPath: '' })}
                          size="small"
                        >
                          <X />
                        </IconButton>
                      </InputAdornment>
                    ) : undefined
                  }}
                  onChange={event =>
                    updateConfig({ OutputPath: event.target.value })
                  }
                  value={outputPath}
                />
              </Grid>
              <Grid item style={{ paddingTop: 16 }}>
                <Button
                  aria-label="Browse for output HTML file"
                  color="primary"
                  onClick={handleBrowseOutput}
                  style={{
                    backgroundColor: BRAND.ocean,
                    color: BRAND.snow,
                    fontFamily: BRAND.fontFamily,
                    fontWeight: 600
                  }}
                  variant="contained"
                >
                  <Box component="span" display="inline-flex" marginRight={1}>
                    <Folder />
                  </Box>
                  Browse
                </Button>
              </Grid>
            </Grid>
          </Grid>

          <Grid item xs={12}>
            <TextField
              fullWidth
              helperText={
                reportMode === 'template'
                  ? 'Replaces {{REPORT_TITLE}} in custom templates.'
                  : undefined
              }
              id="html-report-title"
              label="Report title"
              placeholder={DEFAULT_TITLE}
              onChange={event =>
                updateConfig({ ReportTitle: event.target.value })
              }
              value={reportTitle}
            />
          </Grid>

          {hasIncomingConnection && (
            <Grid item xs={12}>
              <TextField
                error={groupFieldMissing}
                fullWidth
                helperText={
                  groupFieldMissing
                    ? `Field "${groupField}" is not present in the connected input. Select another field or None.`
                    : 'Optionally generate one HTML report per unique value in this column.'
                }
                id="html-report-group-field"
                label="Split report by group (optional)"
                onChange={event =>
                  updateConfig({ GroupField: event.target.value })
                }
                select
                value={groupField}
              >
                <MenuItem value="">None (single report)</MenuItem>
                {incomingFields.map(field => (
                  <MenuItem key={field.name} value={field.name}>
                    {field.name}
                    {field.type ? ` (${field.type})` : ''}
                  </MenuItem>
                ))}
              </TextField>
            </Grid>
          )}

          <Grid item xs={12}>
            <Accordion
              elevation={0}
              expanded={advancedOpen}
              onChange={(_event, isExpanded) => setAdvancedOpen(isExpanded)}
              style={{
                backgroundColor: BRAND.snow,
                border: '1px solid #D9D9D9',
                borderRadius: 4
              }}
            >
              <AccordionSummary
                aria-controls="html-report-advanced-content"
                expandIcon={<ChevronDown />}
                id="html-report-advanced-header"
              >
                <Typography
                  style={{
                    color: BRAND.slate,
                    fontFamily: BRAND.fontFamily,
                    fontSize: 13,
                    fontWeight: 600
                  }}
                >
                  Advanced options
                </Typography>
              </AccordionSummary>
              <AccordionDetails style={{ paddingTop: 0 }}>
                <Grid container spacing={2}>
                  {reportMode === 'template' && (
                    <Grid item xs={12}>
                      <TextField
                        fullWidth
                        helperText="Exact token in your template replaced with the serialised JSON array (default: {{JSON_DATA}})."
                        id="html-report-placeholder"
                        label="JSON placeholder token"
                        placeholder={DEFAULT_PLACEHOLDER}
                        onChange={event =>
                          updateConfig({ PlaceholderToken: event.target.value })
                        }
                        value={placeholderToken}
                      />
                    </Grid>
                  )}

                  <Grid item xs={12}>
                    <FormControlLabel
                      control={
                        <Checkbox
                          checked={prettyJson}
                          color="primary"
                          onChange={event =>
                            updateConfig({ PrettyJson: event.target.checked ? 'True' : 'False' })
                          }
                        />
                      }
                      label="Pretty-print injected JSON (2-space indentation for debugging)"
                    />
                  </Grid>

                  <Grid item xs={12}>
                    <Box
                      style={{
                        backgroundColor: BRAND.dove,
                        borderLeft: `3px solid ${BRAND.slate}`,
                        borderRadius: 4,
                        padding: 16
                      }}
                    >
                      <Typography
                        style={{
                          color: BRAND.slate,
                          fontFamily: BRAND.fontFamily,
                          fontSize: 13,
                          fontWeight: 700,
                          marginBottom: 8
                        }}
                      >
                        Report output &amp; template tokens
                      </Typography>
                      <Typography
                        style={{
                          color: BRAND.slate,
                          fontFamily: BRAND.fontFamily,
                          fontSize: 12,
                          lineHeight: 1.5
                        }}
                      >
                        Each generated HTML report is logged in the Results window as a
                        clickable link to open directly in your browser (just like Output Data
                        and Render). Custom templates also support optional metadata tokens:{' '}
                        <code>{'{{REPORT_TITLE}}'}</code>,{' '}
                        <code>{'{{GENERATED_AT}}'}</code>,{' '}
                        <code>{'{{ROW_COUNT}}'}</code>,{' '}
                        <code>{'{{COLUMN_COUNT}}'}</code>, and{' '}
                        <code>{'{{GROUP_VALUE}}'}</code>.
                      </Typography>
                    </Box>
                  </Grid>
                </Grid>
              </AccordionDetails>
            </Accordion>
          </Grid>
        </Grid>
      </Container>
    </Box>
  );
};

const Tool = () => {
  return (
    <DesignerApi
      messages={{}}
      defaultConfig={{
        Configuration: {
          ReportMode: 'builtin',
          TemplatePath: '',
          OutputPath: '',
          ReportTitle: DEFAULT_TITLE,
          PlaceholderToken: DEFAULT_PLACEHOLDER,
          GroupField: '',
          PrettyJson: 'False'
        }
      }}
    >
      <AyxAppWrapper>
        <App />
      </AyxAppWrapper>
    </DesignerApi>
  );
};

ReactDOM.render(<Tool />, document.getElementById('app'));
