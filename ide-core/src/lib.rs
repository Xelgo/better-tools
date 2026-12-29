use pyo3::prelude::*;
mod calls;
mod code;
mod compare;
mod export;
mod form_files;
mod hashes;
mod module_file;
mod module_index;
mod scan;
mod text_search;

#[pymodule]
fn bt_reader(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add("API_VERSION", 1)?;
    module.add("ExportLink", module.py().get_type::<export::ExportLink>())?;
    module.add_class::<hashes::Cache>()?;
    module.add_class::<code::UsageFilter>()?;
    module.add_class::<module_index::ModuleIndex>()?;
    module.add_class::<calls::CallIndex>()?;
    module.add_function(wrap_pyfunction!(compare::versions, module)?)?;
    module.add_function(wrap_pyfunction!(code::modules, module)?)?;
    module.add_function(wrap_pyfunction!(form_files::form_bases, module)?)?;
    module.add_function(wrap_pyfunction!(form_files::form_files, module)?)?;
    module.add_function(wrap_pyfunction!(hashes::file_digest, module)?)?;
    module.add_function(wrap_pyfunction!(export::export_tree, module)?)?;
    module.add_function(wrap_pyfunction!(scan::scan, module)?)?;
    module.add_function(wrap_pyfunction!(compare::different, module)?)?;
    module.add_function(wrap_pyfunction!(compare::xml_changes, module)?)?;
    Ok(())
}
