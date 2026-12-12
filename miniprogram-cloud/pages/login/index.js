const cloud=require('../../services/cloud');
Page({data:{name:'',password:'',loading:false,error:''},
  async onShow(){if(!cloud.read())return;this.setData({loading:true,error:''});try{await cloud.identify();wx.switchTab({url:'/pages/overview/index'});}catch(error){this.setData({error:error.message});}finally{this.setData({loading:false});}},
  name(e){this.setData({name:e.detail.value});},password(e){this.setData({password:e.detail.value});},
  async login(){if(this.data.loading)return;this.setData({loading:true,error:''});try{await cloud.login(this.data.name.trim(),this.data.password);this.setData({password:''});wx.switchTab({url:'/pages/overview/index'});}catch(error){this.setData({error:error.message});}finally{this.setData({loading:false});}},
  onHide(){this.setData({password:''});}
});
