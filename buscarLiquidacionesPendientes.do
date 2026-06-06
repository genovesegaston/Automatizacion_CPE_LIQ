












<!DOCTYPE html>
<html>
<head>
	<meta http-equiv="Content-Type" content="text/html; charset=iso-8859-1">
	<meta http-equiv="Expires" content="Mon, 06 Jan 1990 00:00:01 GMT">
	<title>AFIP - Administraci&oacute;n Federal de Ingresos P&uacute;blicos</title>
</head>

<link href="../../lpg/jsp/css/jig.css" rel="stylesheet" type="text/css" />
<link href="../../lpg/jsp/css/afip_jig.css" rel="stylesheet" type="text/css" />
<link href="../../lpg/jsp/css/custom.css" rel="stylesheet" type="text/css" />
<link href="../../lpg/jsp/scripts/jquery-ui-1.9.2.custom.css" rel="stylesheet" />

<link rel="stylesheet" href="../../lpg/jsp/scripts/calendar/calendar-blue2.css" type="text/css"/>

<link rel="shortcut icon" href="../../lpg/jsp/favicon.ico">

  <link href="../../lpg/jsp/css/estilos_v1_no_ie.css" rel="stylesheet" type="text/css">


<script type="text/javascript" src="../../lpg/jsp/scripts/logout.js"></script>
<script type="text/javascript" src="../../lpg/jsp/scripts/calendar/calendar.js"></script>
<script type="text/javascript" src="../../lpg/jsp/scripts/calendar/calendar-setup.js"></script>
<script type="text/javascript" src="../../lpg/jsp/scripts/calendar/calendar-es.js"></script>

<script type="text/javascript" src="../../lpg/jsp/scripts/jquery-1.8.3.js"></script>
<script type="text/javascript" src="../../lpg/jsp/scripts/jquery-ui-1.9.2.custom.js"></script>




<script type="text/javascript"> 
	//window.history.forward(1);
	 
//	function Navegador() //Esto no se debería usar! Mejor testear la función que quiero usar, no el navegador
//	{
//		this.nombre = navigator.appName;
//		var ua = navigator.userAgent.split(";")[1];
//		this.version = ua.substring(ua.length-3,ua.length)*1;
//		this.id = "";
//		if (navigator.userAgent.indexOf("MSIE")>=0)
//			this.id = 1;
//		else if (navigator.userAgent.indexOf("Firefox")>=0)
//			this.id = 2;
//		else if (navigator.userAgent.indexOf("Netscape")>=0)
//		this.id = 3;
//	} 

	function goUrl(selecUrl) {
		document.frmGo.action = selecUrl;
		muestraWait();
		document.frmGo.submit();
		t=setTimeout("ocultaWait()",4000);
	}	


	
	function muestraWait(){
		  if (typeof showWait == 'function') {
			  showWait();
		  } 
		  else {
				if(typeof top.window.showWait == 'function') top.window.showWait();
		  }
		}
		
	function ocultaWait(){
		  if (typeof endWait == 'function') {
			  endWait();
		  } 
		  else {
				if(typeof top.window.endWait == 'function') top.window.endWait();
		  }
		}
		

	function selectCombo(formName, comboName, selectedValue) {
		if (selectedValue == null || selectedValue == undefined || selectedValue.length == 0) {
			return;
		}
		
		var selec = eval("document." + formName + "." + comboName);
		var a;
		
		for (a = 0; a < selec.options.length; a++) {
			if (selec.options[a].value == selectedValue) {
				selec.selectedIndex = a;
				break;
			}
		}
	}

	function setCalendar(textField, button) {
		Calendar.setup({
			inputField: textField,
			ifFormat:"%d/%m/%Y",
			daFormat:"%d/%m/%Y",
			button: button,
			align:"Bl",
			singleClick:true,
			firstDay:0,
			cache:true,
			step:1,
			showOthers:true,
			weekNumbers:false
			// range:[2011,2050]
		});
	}
	
	//var navegador = new Navegador();
</script>


<body> 

<center>
		<!-- LOGO -->
<div id=encabezado>
					<table cellspacing="0px" cellpadding="0px" width=100% border=0 style0"tran"
						id="HeaderTableClaveFiscal">
						<tr style="background-color: #000;">
							<td style="width: 215px;" valign="middle" id="logoAyuda" name="logoAyuda">
								<img src="../../lpg/jsp/imagenes/logoNegro.png" width="179px" height="54px" alt="" />
							</td>
							<td style="color: #FFF;text-align: left;" class="contenido">
								
								Usuario: <strong>DE SAN ROMAN MAXIMILIANO</strong>
								<br />
								Representando a:
								
					 			<strong>MACONDO S.R.L.</strong>
								
								
							</td>
							<td style="width: 59px;" valign="middle">
							<img src="../../lpg/jsp/imagenes/logito.png" style="margin: 0px;padding-top: 3px;"/>
							</td>
		
						<!-- <div style="text-align: left;position: absolute;padding-left: 690px;"><img src="../../lpg/jsp/imagenes/logito.png" style="display: inline-block;"/></div>  -->	

						</tr>
					</table>
</div>
		<!-- TITULO DE APLICACION / SALIDA -->
			<div id="contenido_completo">

<table id="BodyTable" cellspacing="0px" cellpadding="0px" border=0 >
	<tr>
		<td valign="top">
									
									<table style="width: 100%;" border="0px" cellspacing="0px" cellpadding="0px">
										<tr>
											<td style="width: 22px; height: 22px; text-align: left;background-image:url(../../lpg/jsp/imagenes/fondo_corner_izq_raya.png);"></td>
											<td valign="bottom" style="background-image:url(../../lpg/jsp/imagenes/tit_fondo_derecha_sombra.png);font-weight:bold;text-shadow:#FFF 0px 1px 4px;text-align:left;">
												&nbsp;CERTIFICACIÓN Y LIQUIDACIÓN ELECTRÓNICA DE GRANOS</td>
											<td  style="background-image: url(../../lpg/jsp/imagenes/tit_fondo_derecha_boton.png); width: 60px; text-align: center;margin-top: 20px;"><a href="#" style="margin-top: 20px;" onclick="salirAplicacion('/lpg');">Salir</a></td>
										</tr>
									</table>




		<!-- BIENVENIDO RAZON SOCIAL -->
							
							<table style="width: 100%;" border=0 cellpadding="0px" cellspacing="0px" >
									<!--<tr>
										<td align="center" height="20" valign="top" style="color:red">
											<b>Por razones de mantenimiento el sistema estará fuera de línea
											por un periodo de 10 hs. a partir del  12/11/2006  a las 10:00 hs.
										</td>
									</tr>
									-->
									<tr>
										<td align="center"  valign="top">
									
									
											<table width=100% cellpadding=0 cellspacing=0 border=0>
												<tr><td class=subtitulo align=center colspan=4>
													<b>Bienvenido
													 
													, DE SAN ROMAN MAXIMILIANO
													</b>
													</td>
												</tr>
								<!--Cuit - Dependencia -->
												<tr>
													<td class='subtitulo_contribuyente' width='1%' style='background-image:url("../../lpg/jsp/imagenes/tit_fondo_derecha_gris.png")'>CUIT:</td>
													<td class=renglon_cuit align=left>
														30708762233
													</td>
													<td class='subtitulo_contribuyente' width='1%' style='background-image:url("../../lpg/jsp/imagenes/tit_fondo_derecha_gris.png")'>Dependencia:</td>
													<td class=renglon_dep width='1%' nowrap>
														AGENCIA-SEDE SALTA
													</td>
												</tr>
											</table>
										</td>
									</tr>
								</table>











	<!--Subtitulo y Contenido-->



						<table cellspacing="0px" cellpadding="0px" width="100%" border=0 align=left>
							<tr>
								<td>	 
									<table border='0' cellpadding='0' cellspacing='0' width='100%' align=left class='closed_top_bottom'><tr><td class='jig_impar closed_bottom traza'><table border='0' cellpadding='0' cellspacing='0' align=left><tr><td valign='middle'><a href='#' onClick='goUrl("terminar.do")'>Menú principal</a></td><td valign='middle'><img src='../../lpg/jsp/imagenes/arrow.gif' width='8px' height='8px' /></td><td valign='middle'><a href='#' onClick='goUrl("liquidacionPrimaria.do")'>Menú principal LPG</a></td></tr></table></td></tr></table>
							</td>
						</tr>

						<tr>
							<td align="center">
								<div class='jig_titulo_con_subtitulo'>Liquidación Primaria de Granos</div>
							</td>
						</tr>
						
						
					 
						<tr><td align="center">
							<div class='jig_subtitulo'>Consulta Liquidaciones Recibidas</div>
							</td>
						</tr>
				</table>

			</td>
		</tr>
		<tr>
			<td align="center">

				 						<div id="divWait" style="display:none">
										<img alt="" src="../../lpg/jsp/imagenes/waitSGr.gif"><br>Procesando...
										</div>

<div style="overflow: hidden; margin-top: -0px;display:block" id="divCentral">

<!--  BODY -->
<div id="divBody">

	
	<!--  FIN DEL HEADER -->
	
	<form name="frmGo" method="post">
		<input type='hidden' name='HTTP_SAVED_ID'value='22388cfe-a94b-4a0f-8d38-02cc562d57e2' />
	</form>
	
	<form name="liquidacionForm" action="buscarLiquidacionesPendientes.do" method="post">
		<input type='hidden' name='HTTP_SAVED_ID'value='22388cfe-a94b-4a0f-8d38-02cc562d57e2' />	
	
			
				<!-- PARTE LOGICA DE validacion.jsp -->
				
		
<br>
		

	   	<table cellspacing="0px" cellpadding="3px" class="jig_table" id="tabla3" width="80%" > 	
		      <th nowrap><label >Fecha Desde</label></th>
		      <th nowrap><label >Fecha Hasta</label></th>
		     <th nowrap><label for="fed">Coe </label></th> 
			<th nowrap><label for="fed">Cuit emisor</label></th> 
		      
		      <td nowrap colspan="4"></td>
		    <tr>
		    </tr>
		     <tr>
		       
		    	<td  > <input type="text" name="fechaStr" size="10" value="01/06/2026" />
		    	<input type="button" name="btnFecha" value="..">
		    	</td><td>
		    	<input type="text" name="fechaHastaStr" size="10" value="06/06/2026" />
		    	<input type="button" name="btnFechaHasta" value="..">
		    	</td>
		    	<td ><input type="text" name="codOperacionStr" size="14"/> </td>
		    	<td ><input type="text" name="cuitStr" size="11"/> </td>
		    	<td  colspan="3"></td>

			<td  align="right" colspan="1" >
			 <input type="button" Class=" bordesRedondos textoGris sombraBlanca highlight" onClick="document.liquidacionForm.submit()" value="Consultar Por Criterio" />
			</td>	
			</tr>
		</table>	
	   	<br>

	   	<table cellspacing="0px" cellpadding="3px" class="jig_table" id="tabla4" width="80%" > 	
		 	
 	       

		    <tr> 
				<th nowrap><label for="fed">Fecha Emisi&oacute;n</label></th>
				<th nowrap><label for="fed">Coe </label></th> 
				<th nowrap><label for="fed">Cuit emisor</label></th> 
		 		<th nowrap><label for="fed">Sistema</label></th> 
				<th nowrap><label for="fed">Tipo operaci&oacute;n</label></th> 
				<th nowrap><label for="fed">Denominaci&oacute;n</label></th>
				<th nowrap><label for="fed">Estado</label></th>
				<th nowrap colspan="2"><label for="fed">Sujeto emisor</label></th>
				<th nowrap><label for="fed">Acci&oacute;n</label></th>
		    </tr>
		    
	    	
				
				<tr class='jig_impar'>
					<td>04/06/2026</td>
			       	<td>330131559353</td> 
		         	<td>30502874353</td> 
			       	<td>WS</td> 
					<td>Compraventa de granos</td> 
			       	<td>ACEITERA GENERAL DEHEZA S.A.</td>
			       	<td style="text-align: center;">
			    		
						
						Activo
						
					</td>
			       	<td>COMPRADOR</td>
			       	
			       	<td></td>
			    
			    
			    <td style="text-align: center">
			    <a
					href='#' 
					onClick="javascript:getElementById('dw').src ='pd.jsp?liqCodigo=45870878&action=generarReporte.do?liqCodigo=45870878';">
					<img src="../../lpg/jsp/imagenes/pdf_icon.png"  width="16px" height="16px" alt="Ver Liquidaci&oacute;n" title="Ver Liquidaci&oacute;n" border=0 />
				</a>
				</td>
				
								
				
 
				
					
		 		 
			 </th>
				
	  	 	 </tr>
				</tr>
			
				
				<tr class='jig_par'>
					<td>04/06/2026</td>
			       	<td>330131559365</td> 
		         	<td>30502874353</td> 
			       	<td>WS</td> 
					<td>Compraventa de granos</td> 
			       	<td>ACEITERA GENERAL DEHEZA S.A.</td>
			       	<td style="text-align: center;">
			    		
						
						Activo
						
					</td>
			       	<td>COMPRADOR</td>
			       	
			       	<td></td>
			    
			    
			    <td style="text-align: center">
			    <a
					href='#' 
					onClick="javascript:getElementById('dw').src ='pd.jsp?liqCodigo=45870898&action=generarReporte.do?liqCodigo=45870898';">
					<img src="../../lpg/jsp/imagenes/pdf_icon.png"  width="16px" height="16px" alt="Ver Liquidaci&oacute;n" title="Ver Liquidaci&oacute;n" border=0 />
				</a>
				</td>
				
								
				
 
				
					
		 		 
			 </th>
				
	  	 	 </tr>
				</tr>
			
				
				<tr class='jig_impar'>
					<td>03/06/2026</td>
			       	<td>330131542238</td> 
		         	<td>30502874353</td> 
			       	<td>WS</td> 
					<td>Compraventa de granos</td> 
			       	<td>ACEITERA GENERAL DEHEZA S.A.</td>
			       	<td style="text-align: center;">
			    		
						
						Activo
						
					</td>
			       	<td>COMPRADOR</td>
			       	
			       	<td></td>
			    
			    
			    <td style="text-align: center">
			    <a
					href='#' 
					onClick="javascript:getElementById('dw').src ='pd.jsp?liqCodigo=45845484&action=generarReporte.do?liqCodigo=45845484';">
					<img src="../../lpg/jsp/imagenes/pdf_icon.png"  width="16px" height="16px" alt="Ver Liquidaci&oacute;n" title="Ver Liquidaci&oacute;n" border=0 />
				</a>
				</td>
				
								
				
 
				
					
		 		 
			 </th>
				
	  	 	 </tr>
				</tr>
			
				
				<tr class='jig_par'>
					<td>03/06/2026</td>
			       	<td>330131542221</td> 
		         	<td>30502874353</td> 
			       	<td>WS</td> 
					<td>Compraventa de granos</td> 
			       	<td>ACEITERA GENERAL DEHEZA S.A.</td>
			       	<td style="text-align: center;">
			    		
						
						Activo
						
					</td>
			       	<td>COMPRADOR</td>
			       	
			       	<td></td>
			    
			    
			    <td style="text-align: center">
			    <a
					href='#' 
					onClick="javascript:getElementById('dw').src ='pd.jsp?liqCodigo=45845467&action=generarReporte.do?liqCodigo=45845467';">
					<img src="../../lpg/jsp/imagenes/pdf_icon.png"  width="16px" height="16px" alt="Ver Liquidaci&oacute;n" title="Ver Liquidaci&oacute;n" border=0 />
				</a>
				</td>
				
								
				
 
				
					
		 		 
			 </th>
				
	  	 	 </tr>
				</tr>
			
				
				<tr class='jig_impar'>
					<td>03/06/2026</td>
			       	<td>330131540695</td> 
		         	<td>30700869918</td> 
			       	<td>WS</td> 
					<td>Compraventa de granos - Ajuste Contrato</td> 
			       	<td>BUNGE ARGENTINA S. A.</td>
			       	<td style="text-align: center;">
			    		
						
						Activo
						
					</td>
			       	<td>COMPRADOR</td>
			       	
			       	<td></td>
			    
			    
			    <td style="text-align: center">
			    <a
					href='#' 
					onClick="javascript:getElementById('dw').src ='pd.jsp?liqCodigo=45843427&action=generarReporteDebitoCredito.do?coe=330131540695';">
					<img src="../../lpg/jsp/imagenes/pdf_icon.png"  width="16px" height="16px" alt="Ver Liquidaci&oacute;n" title="Ver Liquidaci&oacute;n" border=0 />
				</a>
				</td>
				
								
				
 
				
					
		 		 
			 </th>
				
	  	 	 </tr>
				</tr>
			
				
				<tr class='jig_par'>
					<td>04/06/2026</td>
			       	<td>330131559357</td> 
		         	<td>30502874353</td> 
			       	<td>WS</td> 
					<td>Compraventa de granos</td> 
			       	<td>ACEITERA GENERAL DEHEZA S.A.</td>
			       	<td style="text-align: center;">
			    		
						
						Activo
						
					</td>
			       	<td>COMPRADOR</td>
			       	
			       	<td></td>
			    
			    
			    <td style="text-align: center">
			    <a
					href='#' 
					onClick="javascript:getElementById('dw').src ='pd.jsp?liqCodigo=45870888&action=generarReporte.do?liqCodigo=45870888';">
					<img src="../../lpg/jsp/imagenes/pdf_icon.png"  width="16px" height="16px" alt="Ver Liquidaci&oacute;n" title="Ver Liquidaci&oacute;n" border=0 />
				</a>
				</td>
				
								
				
 
				
					
		 		 
			 </th>
				
	  	 	 </tr>
				</tr>
			
				
				<tr class='jig_impar'>
					<td>04/06/2026</td>
			       	<td>330131559355</td> 
		         	<td>30502874353</td> 
			       	<td>WS</td> 
					<td>Compraventa de granos</td> 
			       	<td>ACEITERA GENERAL DEHEZA S.A.</td>
			       	<td style="text-align: center;">
			    		
						
						Activo
						
					</td>
			       	<td>COMPRADOR</td>
			       	
			       	<td></td>
			    
			    
			    <td style="text-align: center">
			    <a
					href='#' 
					onClick="javascript:getElementById('dw').src ='pd.jsp?liqCodigo=45870884&action=generarReporte.do?liqCodigo=45870884';">
					<img src="../../lpg/jsp/imagenes/pdf_icon.png"  width="16px" height="16px" alt="Ver Liquidaci&oacute;n" title="Ver Liquidaci&oacute;n" border=0 />
				</a>
				</td>
				
								
				
 
				
					
		 		 
			 </th>
				
	  	 	 </tr>
				</tr>
			
				
				<tr class='jig_par'>
					<td>04/06/2026</td>
			       	<td>330131559359</td> 
		         	<td>30502874353</td> 
			       	<td>WS</td> 
					<td>Compraventa de granos</td> 
			       	<td>ACEITERA GENERAL DEHEZA S.A.</td>
			       	<td style="text-align: center;">
			    		
						
						Activo
						
					</td>
			       	<td>COMPRADOR</td>
			       	
			       	<td></td>
			    
			    
			    <td style="text-align: center">
			    <a
					href='#' 
					onClick="javascript:getElementById('dw').src ='pd.jsp?liqCodigo=45870890&action=generarReporte.do?liqCodigo=45870890';">
					<img src="../../lpg/jsp/imagenes/pdf_icon.png"  width="16px" height="16px" alt="Ver Liquidaci&oacute;n" title="Ver Liquidaci&oacute;n" border=0 />
				</a>
				</td>
				
								
				
 
				
					
		 		 
			 </th>
				
	  	 	 </tr>
				</tr>
			
				
				<tr class='jig_impar'>
					<td>03/06/2026</td>
			       	<td>330131542241</td> 
		         	<td>30502874353</td> 
			       	<td>WS</td> 
					<td>Compraventa de granos</td> 
			       	<td>ACEITERA GENERAL DEHEZA S.A.</td>
			       	<td style="text-align: center;">
			    		
						
						Activo
						
					</td>
			       	<td>COMPRADOR</td>
			       	
			       	<td></td>
			    
			    
			    <td style="text-align: center">
			    <a
					href='#' 
					onClick="javascript:getElementById('dw').src ='pd.jsp?liqCodigo=45845487&action=generarReporte.do?liqCodigo=45845487';">
					<img src="../../lpg/jsp/imagenes/pdf_icon.png"  width="16px" height="16px" alt="Ver Liquidaci&oacute;n" title="Ver Liquidaci&oacute;n" border=0 />
				</a>
				</td>
				
								
				
 
				
					
		 		 
			 </th>
				
	  	 	 </tr>
				</tr>
			
				
				<tr class='jig_par'>
					<td>03/06/2026</td>
			       	<td>330131542216</td> 
		         	<td>30502874353</td> 
			       	<td>WS</td> 
					<td>Compraventa de granos</td> 
			       	<td>ACEITERA GENERAL DEHEZA S.A.</td>
			       	<td style="text-align: center;">
			    		
						
						Activo
						
					</td>
			       	<td>COMPRADOR</td>
			       	
			       	<td></td>
			    
			    
			    <td style="text-align: center">
			    <a
					href='#' 
					onClick="javascript:getElementById('dw').src ='pd.jsp?liqCodigo=45845462&action=generarReporte.do?liqCodigo=45845462';">
					<img src="../../lpg/jsp/imagenes/pdf_icon.png"  width="16px" height="16px" alt="Ver Liquidaci&oacute;n" title="Ver Liquidaci&oacute;n" border=0 />
				</a>
				</td>
				
								
				
 
				
					
		 		 
			 </th>
				
	  	 	 </tr>
				</tr>
			
				
				<tr class='jig_impar'>
					<td>03/06/2026</td>
			       	<td>330131542226</td> 
		         	<td>30502874353</td> 
			       	<td>WS</td> 
					<td>Compraventa de granos</td> 
			       	<td>ACEITERA GENERAL DEHEZA S.A.</td>
			       	<td style="text-align: center;">
			    		
						
						Activo
						
					</td>
			       	<td>COMPRADOR</td>
			       	
			       	<td></td>
			    
			    
			    <td style="text-align: center">
			    <a
					href='#' 
					onClick="javascript:getElementById('dw').src ='pd.jsp?liqCodigo=45845472&action=generarReporte.do?liqCodigo=45845472';">
					<img src="../../lpg/jsp/imagenes/pdf_icon.png"  width="16px" height="16px" alt="Ver Liquidaci&oacute;n" title="Ver Liquidaci&oacute;n" border=0 />
				</a>
				</td>
				
								
				
 
				
					
		 		 
			 </th>
				
	  	 	 </tr>
				</tr>
			
				
				<tr class='jig_par'>
					<td>03/06/2026</td>
			       	<td>330131542229</td> 
		         	<td>30502874353</td> 
			       	<td>WS</td> 
					<td>Compraventa de granos</td> 
			       	<td>ACEITERA GENERAL DEHEZA S.A.</td>
			       	<td style="text-align: center;">
			    		
						
						Activo
						
					</td>
			       	<td>COMPRADOR</td>
			       	
			       	<td></td>
			    
			    
			    <td style="text-align: center">
			    <a
					href='#' 
					onClick="javascript:getElementById('dw').src ='pd.jsp?liqCodigo=45845475&action=generarReporte.do?liqCodigo=45845475';">
					<img src="../../lpg/jsp/imagenes/pdf_icon.png"  width="16px" height="16px" alt="Ver Liquidaci&oacute;n" title="Ver Liquidaci&oacute;n" border=0 />
				</a>
				</td>
				
								
				
 
				
					
		 		 
			 </th>
				
	  	 	 </tr>
				</tr>
			
				
				<tr class='jig_impar'>
					<td>04/06/2026</td>
			       	<td>330131559360</td> 
		         	<td>30502874353</td> 
			       	<td>WS</td> 
					<td>Compraventa de granos</td> 
			       	<td>ACEITERA GENERAL DEHEZA S.A.</td>
			       	<td style="text-align: center;">
			    		
						
						Activo
						
					</td>
			       	<td>COMPRADOR</td>
			       	
			       	<td></td>
			    
			    
			    <td style="text-align: center">
			    <a
					href='#' 
					onClick="javascript:getElementById('dw').src ='pd.jsp?liqCodigo=45870892&action=generarReporte.do?liqCodigo=45870892';">
					<img src="../../lpg/jsp/imagenes/pdf_icon.png"  width="16px" height="16px" alt="Ver Liquidaci&oacute;n" title="Ver Liquidaci&oacute;n" border=0 />
				</a>
				</td>
				
								
				
 
				
					
		 		 
			 </th>
				
	  	 	 </tr>
				</tr>
				
				
	 	</table> 
	 	<br/>
	 	
<script type="text/javascript">
var frm = document.liquidacionForm;

setCalendar(frm.fechaStr, frm.btnFecha);
setCalendar(frm.fechaHastaStr, frm.btnFechaHasta);

function finalizar(coe) {

	var Alerta = $(
			'<div><a><center> El comprobante seleccionado se encuentra en proceso de anulaci&oacute;n, desea confirmar la anulaci&oacuten del mismo?</center></a></div>')
			.dialog(
					{
						autoOpen : false,
						width : '300',
						modal : true,
						buttons : {
							"CONFIRMAR" : function() {
								Alerta.dialog('destroy');
								$.getJSON(
									'lpgConfirmarAnulacion.do?coe='
											+ coe,
									function(result) {
										if (result.resultado == 'OK') {
											alert(result.mensaje);
											var frm = document.liquidacionForm;
											frm.action = "buscarLiquidacionesPendientes.do";
											frm.submit();

										} else if (result.resultado == 'ERROR') {
											alert(result.mensaje);
										}
									});
							},
							"RECHAZAR" : function() {
								Alerta.dialog('destroy');
								$.getJSON(
									'lpgRechazarAnulacion.do?coe='
											+ coe,
									function(result) {
										if (result.resultado == 'OK') {
											alert(result.mensaje);
											var frm = document.liquidacionForm;
											frm.action = "buscarLiquidacionesPendientes.do";
											frm.submit();

										} else if (result.resultado == 'ERROR') {
											alert(result.mensaje);
										}
									});
							},
							"CANCELAR" : function() {
								$(this).empty();
								Alerta.dialog('destroy');
							},
						},
						title : "<a style='display:inline-block; margin: 0 auto;vertical-align: middle;' class='ui-icon ui-icon-alert'></a> Anular Liquidacion ",
						close : function() {
							$(this).empty();
							Alerta.dialog('destroy');
						}
					});
	Alerta.dialog('open');

}
</script>


<!-- page footer -->

											
			
<!-- FIN DEL CUERPO --> 

<!-- INICIO PIE DE PAGINA -->
<br>
<div id="divFooter" >
	<form name="frm_footer">
		
					<table border="0" cellpaddign="0" cellspacing="10"><tr>	
						
							<td align="center"><input type="button" Class="botonVolverMenuPrincipal bordesRedondos textoGris sombraBlanca highlight" onClick="goUrl('terminar.do')" value="Menú principal" /></td>	
						
					</tr></table>
		

	</form>
</div>

										</td>
									</tr>
								</table>
					<!--BodyTable-->
					
					<div class="spacer25px"><!-- IE Fix --></div><!-- redondea al final -->
</div>
			<div class="footer">
				<div class="spacer5px"><!-- IE Fix --></div>
				<div class="spacer5px"><!-- IE Fix --></div>
				<div class="spacer5px"><!-- IE Fix --></div>
				<div align="left" style="color: #888;float: left; padding-left:10px;"><strong>Sábado, 6 de Junio de 2026 </strong></div>
				<div align="right" style="color: #888;float: left; padding-left:30px">Autenticado por:
					<strong>
					 
						<strong>AGENCIA DE RECAUDACION Y CONTROL ADUANERO</strong>
					
					</strong>
<!-- 				</div> -->
				<div align="right" style="color: #888;float: right; padding-left:30px;"><strong>21.8.6-rc10</strong></div>
			</div>


	
	<!-- 
	 -->	

</div>

<!-- contenido_completo-->
</center>
<script type="text/javascript"> 
var evt = window.event;
function addListeners(ob){
	addEvent(ob,"submit",showWait);
}

function addEvent(el, evname, func) {
	if (el.attachEvent) { // IE
		el.attachEvent("on" + evname, func);
	} else if (el.addEventListener) { // Gecko / W3C
		el.addEventListener(evname, func, true);
	} else {
		el["on" + evname] = func;
	}
};



function showWait(){
	dW = document.getElementById("divWait");
	dC = document.getElementById("divCentral");
	dW.style.display ="block";
	dC.style.display ="none";
}
function endWait(){
	dW = document.getElementById("divWait");
	dC = document.getElementById("divCentral");
	dW.style.display ="none";
	dC.style.display ="block";
}

for(j=0;j<document.forms.length;j++){
	addListeners(document.forms[j]);
	addEvent(document,'blur',endWait);
}
	
</script>

<script src="/faro/faro-web-sdk.1.19.0.iife.js"/>

<<script type="text/javascript">
  window.GrafanaFaroWebSdk.initializeFaro({
	url: 'https://alloy.observabilidad.labdso.afip.gob.ar:12347/v1/traces',
    app: {
      name: 'lpg',
      version : '21.8.6-rc10',
      environment: 'homo'
    },
    instrumentations: {
    	...window.GrafanaFaroWebSdk.getWebInstrumentations({captureConsole: true})
    }
  });
  
  window.pushLog = function(level, msg, extra) {
	  window.GrafanaFaroWebSdk.faro.api.pushLog([ { level: level, message: msg, context: extra} ])
  };
  

  window.pushError = function(err, extra) {
	  window.GrafanaFaroWebSdk.faro.api.pushError(err, extra);
  }
  
</script>

</body>


<iframe src="" name="dw" id="dw" style="display:none"></iframe>

</html>